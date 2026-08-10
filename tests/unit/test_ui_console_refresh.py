from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "src/reglineage/agent/static"


class UiConsoleRefreshContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.script = (STATIC / "app.js").read_text()
        cls.page = (STATIC / "index.html").read_text()
        cls.css = (STATIC / "app.css").read_text()

    def test_polling_is_single_flight_visible_abortable_and_last_good(self):
        self.assertIn("const POLL_MS = 1000", self.script)
        self.assertIn("pollController = new AbortController()", self.script)
        self.assertIn("if (unloading || pollController) return", self.script)
        self.assertIn("setTimeout(pollConsole, delay)", self.script)
        self.assertNotIn("setInterval(", self.script)
        self.assertIn("document.hidden || dialogsOpen() || decisionInFlight", self.script)
        self.assertIn("visibilitychange", self.script)
        self.assertIn("pagehide", self.script)
        self.assertIn("pollController?.abort()", self.script)
        self.assertIn("last good state retained", self.script)
        self.assertIn("data.revision || JSON.stringify(data)", self.script)
        self.assertIn("revision !== stateRevision", self.script)

    def test_browser_formats_server_copy_actions_modes_and_full_values_only(self):
        self.assertIn("review.copy", self.script)
        self.assertIn("consoleState?.next_terminal_action", self.script)
        self.assertIn("action.command", self.script)
        self.assertNotIn("python -m reglineage taxi-repair", self.script)
        self.assertNotIn("ALLOW_TRANSFORMED: borough_only", self.script)
        self.assertNotIn("Approve publication", self.script)
        self.assertIn("data-copy=\"${esc(value)}\"", self.script)
        self.assertIn("Local console polling", self.script)
        self.assertIn("Local console polling is not DataHub CDC", self.script)
        self.assertIn('id="connection-status"', self.page)

    def test_presenter_navigation_fit_focus_and_reduced_motion_contracts(self):
        for key in ("ArrowRight", "ArrowLeft", "Home", "End"):
            self.assertIn(key, self.script)
        self.assertIn("/^[1-4]$/", self.script)
        self.assertIn("target.matches('input, textarea, select')", self.script)
        self.assertIn("body.presenter .app-shell", self.css)
        self.assertIn("grid-template-rows: 58px minmax(0, 1fr) 78px", self.css)
        self.assertIn("aspect-ratio: 16 / 9", self.css)
        self.assertIn("--amber: #9F6000", self.css)
        self.assertIn("@media (prefers-reduced-motion: reduce)", self.css)
        self.assertIn(":focus-visible", self.css)
        self.assertEqual(self.page.count('aria-controls="stage"'), 4)
        self.assertIn('aria-labelledby="tab-session"', self.page)
        self.assertIn("setAttribute('aria-labelledby', button.id)", self.script)
        review = self.page[
            self.page.index('<dialog id="review-dialog"') : self.page.index(
                "</dialog>", self.page.index('<dialog id="review-dialog"')
            )
        ]
        self.assertIn('id="error" class="error" role="alert"', review)

    def test_evidence_stage_is_compact_and_drawer_retains_full_proof(self):
        self.assertIn("function renderEvidence", self.script)
        self.assertIn("function evidenceBody", self.script)
        self.assertIn("Fresh readback failed. No replacement was activated.", self.script)
        self.assertIn("Fresh readback has not run.", self.script)
        self.assertIn("Full ContextPatch, hashes, audit events", self.script)
        self.assertIn("Publication manifest", self.script)
        self.assertIn("Readback receipt", self.script)
        self.assertIn('id="evidence-drawer"', self.page)


if __name__ == "__main__":
    unittest.main()
