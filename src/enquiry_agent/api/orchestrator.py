"""Session orchestrator connecting extraction, validation, Playwright filling, and audit DB."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from enquiry_agent.api.logging_utils import get_logger, safe_log_fields
from enquiry_agent.browser import (
    BrowserSessionManager,
    CustomerMatchError,
    EnquiryFormFiller,
    FormLayoutError,
    LoginRequiredError,
)
from enquiry_agent.config import Settings
from enquiry_agent.extraction import ExtractionError, ExtractionService, GeminiExtractor, LLMExtractor
from enquiry_agent.models import (
    AnswerSubmission,
    DraftEnquiry,
    Enquiry,
    Question,
    QuestionGroup,
    QuestionType,
    SessionState,
)
from enquiry_agent.storage import AuditDatabase, FileStore, SessionRecord
from enquiry_agent.validation import apply_answers, generate_questions, validate_draft


class AgentOrchestrator:
    """Coordinates the full lifecycle of an enquiry session."""

    def __init__(
        self,
        settings: Settings,
        extractor: LLMExtractor | None = None,
        filler: EnquiryFormFiller | None = None,
    ) -> None:
        self.settings = settings
        self.logger = get_logger("enquiry_agent", settings.log_level)
        self.db = AuditDatabase(settings.database_path)
        self.files = FileStore(settings.files_dir)
        self._custom_extractor = extractor
        self.filler = filler or EnquiryFormFiller()

        # Run retention cleanup on startup
        removed = self.files.cleanup_expired(settings.retention_days)
        if removed:
            self.logger.info(f"Retention cleanup removed {len(removed)} expired session folders.")

    def _get_extractor(self) -> LLMExtractor:
        if self._custom_extractor is not None:
            return self._custom_extractor
        fallbacks = [
            m.strip()
            for m in self.settings.gemini_fallback_models.split(",")
            if m.strip()
        ]
        return GeminiExtractor(
            api_key=self.settings.gemini_api_key,
            model=self.settings.gemini_model,
            fallback_models=fallbacks,
            vision_model=self.settings.gemini_vision_model,
            thinking_level=self.settings.gemini_thinking_level,
        )

    def create_session(self, dry_run: bool | None = None) -> SessionRecord:
        effective_dry = self.settings.dry_run if dry_run is None else dry_run
        sess = self.db.create_session(dry_run=effective_dry)
        self.logger.info(safe_log_fields(sess.id, "session_created", dry_run=effective_dry))
        return sess

    def _answered_paths(self, sess: SessionRecord) -> set[str]:
        answered: set[str] = set()
        for entry in sess.answers_json:
            for p in entry.get("answered_paths", []):
                answered.add(p)
        return answered

    def extract(
        self,
        session_id: str,
        uploaded_files: list[tuple[str, bytes]] | None = None,
        operator_text: str = "",
    ) -> SessionRecord:
        sess = self.db.get_session(session_id)
        saved_paths: list[Path] = []
        for filename, data in uploaded_files or []:
            path = self.files.save_upload(session_id, filename, data)
            self.db.add_source_file(session_id, str(path))
            saved_paths.append(path)

        try:
            service = ExtractionService(self._get_extractor())
            draft = service.extract_from_inputs(
                file_paths=saved_paths,
                operator_text=operator_text,
            )
        except ExtractionError as exc:
            self.logger.warning(safe_log_fields(session_id, "extraction_failed", reason=str(exc)))
            return self.db.transition(
                session_id,
                SessionState.EXTRACTION_FAILED,
                reason="extraction_error",
                error_message=str(exc),
            )
        except Exception as exc:
            self.logger.exception(safe_log_fields(session_id, "extraction_unexpected_error"))
            return self.db.transition(
                session_id,
                SessionState.EXTRACTION_FAILED,
                reason="unexpected_extraction_error",
                error_message=f"Extraction failed: {exc}",
            )

        dup_id = self.db.find_recent_duplicate(session_id, draft, hours=24)
        dup_msg = (
            f"Possible duplicate of session '{dup_id}' created within the last 24 hours."
            if dup_id
            else None
        )
        self.db.update_draft(session_id, draft, duplicate_warning=dup_msg)
        self.db.transition(session_id, SessionState.EXTRACTED, reason="extraction_succeeded")
        self.logger.info(safe_log_fields(session_id, "extracted", files=len(saved_paths)))
        return self.revalidate(session_id)

    def revalidate(self, session_id: str) -> SessionRecord:
        sess = self.db.get_session(session_id)
        answered = self._answered_paths(sess)
        report = validate_draft(sess.draft, answered_paths=answered)
        qgroup = generate_questions(report, answered_paths=answered)
        self.db.record_questions(
            session_id, [q.model_dump(mode="json") for q in qgroup.questions]
        )

        dup_id = self.db.find_recent_duplicate(session_id, sess.draft, hours=24)
        dup_msg = (
            f"Possible duplicate of session '{dup_id}' created within the last 24 hours."
            if dup_id
            else None
        )
        self.db.update_draft(session_id, sess.draft, duplicate_warning=dup_msg)

        target_state = SessionState.READY if report.is_valid else SessionState.NEEDS_INFO
        if sess.state != target_state:
            sess = self.db.transition(
                session_id,
                target_state,
                reason="validation_passed" if report.is_valid else "missing_or_uncertain_fields",
            )
        else:
            sess = self.db.get_session(session_id)
        self.logger.info(
            safe_log_fields(
                session_id,
                "validated",
                fields=[q.path for q in qgroup.questions],
                state=sess.state.value,
            )
        )
        return sess

    def answer_questions(
        self, session_id: str, submission: AnswerSubmission
    ) -> SessionRecord:
        sess = self.db.get_session(session_id)
        open_q = QuestionGroup(
            questions=[Question.model_validate(q) for q in sess.questions_json]
        )
        prev_answered = self._answered_paths(sess)
        updated_draft, new_answered = apply_answers(
            sess.draft, open_q, submission, answered_paths=prev_answered
        )
        self.db.update_draft(session_id, updated_draft)
        self.db.record_answers(
            session_id,
            {
                "answers": submission.answers,
                "free_text": submission.free_text,
                "answered_paths": sorted(new_answered),
            },
        )
        return self.revalidate(session_id)

    def update_draft(self, session_id: str, draft: DraftEnquiry) -> SessionRecord:
        sess = self.db.get_session(session_id)
        if sess.state == SessionState.AWAITING_APPROVAL:
            self.db.transition(session_id, SessionState.READY, reason="operator_edited_draft")
        self.db.update_draft(session_id, draft)
        self.db.log_event(session_id, "draft_edited_by_operator", {})
        return self.revalidate(session_id)

    def _browser_manager(self) -> BrowserSessionManager:
        return BrowserSessionManager(
            form_url=self.settings.form_url,
            cdp_url=self.settings.browser_cdp_url,
            user_data_dir=(
                None
                if self.settings.browser_cdp_url.strip()
                else self.settings.playwright_user_data_dir
            ),
            headless=self.settings.headless,
        )

    def fill_form(self, session_id: str) -> SessionRecord:
        sess = self.db.get_session(session_id)
        if sess.state not in (
            SessionState.READY,
            SessionState.FILL_FAILED,
            SessionState.AWAITING_APPROVAL,
        ):
            raise ValueError(
                f"Cannot fill form while session is in state '{sess.state.value}'."
            )

        try:
            strict_enquiry: Enquiry = sess.draft.to_strict()
        except Exception as exc:
            raise ValueError(f"Draft is incomplete or invalid: {exc}") from exc

        if sess.state != SessionState.FILLING:
            sess = self.db.transition(session_id, SessionState.FILLING, reason="start_browser_fill")

        shot_dir = self.files.session_dir(session_id) / "screenshots"
        mgr = self._browser_manager()
        try:
            with mgr.open_page() as page:
                fill_res = self.filler.fill(page, strict_enquiry, shot_dir)
        except LoginRequiredError as exc:
            msg = f"{exc} Please log into the target web app and click 'Fill Form' to resume."
            self.db.record_questions(
                session_id,
                [
                    Question(
                        id="q1",
                        path="auth.login",
                        section="Sender",
                        text=msg,
                        type=QuestionType.CONFIRM,
                        options=["I have logged in"],
                        reason="login_required",
                    ).model_dump(mode="json")
                ],
            )
            return self.db.transition(
                session_id,
                SessionState.NEEDS_INFO,
                reason="login_required",
                error_message=msg,
            )
        except CustomerMatchError as exc:
            updated_draft = sess.draft.model_copy(deep=True)
            updated_draft.customer_candidates = (
                exc.candidates if exc.mode == "multiple" else ["__NONE__"]
            )
            self.db.update_draft(session_id, updated_draft)
            self.db.transition(
                session_id,
                SessionState.NEEDS_INFO,
                reason=f"customer_match_{exc.mode}",
                error_message=str(exc),
            )
            return self.revalidate(session_id)
        except (FormLayoutError, Exception) as exc:
            self.logger.warning(safe_log_fields(session_id, "fill_failed", error=str(exc)))
            return self.db.transition(
                session_id,
                SessionState.FILL_FAILED,
                reason="fill_error",
                error_message=str(exc),
            )

        self.db.update_fill_artifacts(
            session_id,
            screenshots=fill_res.screenshots,
            readback=fill_res.to_dict(),
        )
        return self.db.transition(
            session_id,
            SessionState.AWAITING_APPROVAL,
            reason="filled_awaiting_operator_approval",
        )

    def approve_and_submit(self, session_id: str) -> SessionRecord:
        sess = self.db.get_session(session_id)
        if sess.state not in (SessionState.AWAITING_APPROVAL, SessionState.SUBMIT_FAILED):
            raise ValueError(
                f"Mandatory approval gate: session must be AWAITING_APPROVAL (current: {sess.state.value})."
            )

        if sess.dry_run or self.settings.dry_run:
            self.db.log_event(
                session_id,
                "dry_run_submit_blocked",
                {"message": "Dry-run mode active: Create Enquiry was NOT clicked."},
            )
            return self.db.get_session(session_id)

        strict_enquiry = sess.draft.to_strict()
        shot_dir = self.files.session_dir(session_id) / "screenshots"
        mgr = self._browser_manager()
        try:
            with mgr.open_page() as page:
                # Ensure form is open & filled if attaching fresh, or submit directly if already open
                modal_open = page.get_by_role("heading", name="Created Enquiry").count() > 0 and page.get_by_role("heading", name="Created Enquiry").first.is_visible()
                if not modal_open:
                    self.filler.fill(page, strict_enquiry, shot_dir)
                sub_res = self.filler.submit(page, shot_dir, dry_run=False)
        except LoginRequiredError as exc:
            return self.db.transition(
                session_id,
                SessionState.SUBMIT_FAILED,
                reason="login_required_on_submit",
                error_message=f"{exc} Please log in again and retry.",
            )
        except Exception as exc:
            return self.db.transition(
                session_id,
                SessionState.SUBMIT_FAILED,
                reason="submit_exception",
                error_message=str(exc),
            )

        shots = list(sess.screenshots)
        if sub_res.screenshot:
            shots.append(sub_res.screenshot)
        readback = dict(sess.readback)
        readback["submit_outcome"] = sub_res.message
        self.db.update_fill_artifacts(session_id, screenshots=shots, readback=readback)

        if not sub_res.submitted:
            return self.db.transition(
                session_id,
                SessionState.SUBMIT_FAILED,
                reason="portal_rejected_submit",
                error_message=sub_res.message,
            )

        self.db.log_event(session_id, "submitted_confirmed", {"message": sub_res.message})
        return self.db.transition(
            session_id, SessionState.SUBMITTED, reason="operator_approved_and_submitted"
        )

    def cancel(self, session_id: str) -> SessionRecord:
        return self.db.transition(session_id, SessionState.CANCELLED, reason="operator_cancelled")
