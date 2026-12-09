# Global Blocks project overview

Reviewed 9 December 2026 against the standalone prototype and benchmark branch. The project aims to keep deliberately shared passages current under ordinary filesystem reads and preserve readable snapshots offline. The prototype has Linux mount and editor-save evidence, safe stale-edit handling, and an opt-in Codex hook that tracks verified live reads. Native distribution and authenticated remote publishing have separate acceptance gates.

The results favor a narrower claim about adoption. Ordinary bulk edits matched the document outcome on a real downstream documentation task after two changes, with less measured setup and review. The strongest candidate for further work is coordinating in-flight tasks whose workers have consumed stale facts. Targeting by prior read reached every affected simulated reader, avoided pinned and unrelated readers, and repeatedly notified tasks that had ended. Explicit task closure and compact notices deserve testing against ordinary source-revision checks in independent groups of real agents. General savings and actual model-context membership remain open.

[Project chronicle](2026-12-09.md) · [Acceptance gates](../portable/ACCEPTANCE.md) · [Measured trials and next experiment](../portable/research/maintenance_swarm/README.md)
