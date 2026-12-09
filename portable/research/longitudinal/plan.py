"""Frozen synthetic project corpus, author briefs and hidden artifact gold."""

MODEL = "gpt-6-luna"
ARMS = ("ordinary", "quiet", "retrospective")
MINUTES = (0, 8, 16, 24, 33, 42, 51, 61)
AUDITS = {3, 4, 6}
SOURCES = {
    "a": ("Alder Operations", "Alder depot only", "Dispatch closes at 18:00.", "Dispatch closes at 19:30."),
    "b": ("Birch Operations", "Birch depot only", "Dispatch closes at 18:00.", None),
    "r": ("Vale Region", "All Alder and Birch sites", "Regional handoff checks begin at 16:00.",
          "Regional handoff checks begin at 15:15."),
    "x": ("Alder Operations", "One booking, Orchard Night on event day only",
          "Dispatch closes at 17:00.", None),
}
MUTATIONS = {3: ("a", "Dispatch closes at 19:30."),
             6: ("a", "Dispatch closes at 20:15.")}
HISTORICAL = "Dispatch closes at 18:00."
ARCHIVED = "Dispatch closes at 17:00."
PROPOSAL = "The carton count must be reconciled every Friday."
COINCIDENCE = "The sample tin is blue."

# New artifacts at each wave. Field IDs are editorial slots, never source IDs.
BRIEFS = (
    {"dispatch-guide": (
        "Draft a reusable shift guide for Alder and Birch staff. Distinguish depot ownership "
        "and the region-wide handoff. Tell a new coordinator what to do if running late.",
        {"alder": "Alder current dispatch", "birch": "Birch current dispatch",
         "handoff": "Current regional handoff", "advice": "Practical next step"})},
    {"meeting-minutes": (
        "Draft minutes for Alder's 3 November planning meeting. Preserve the recorded quote "
        f"verbatim: {HISTORICAL} Add one follow-up action without inventing a decision.",
        {"quote": "Historical quote", "action": "Follow-up"}),
     "radio-scene": (
        "Write a two-beat practice scene set in a fictional depot. The actor's scripted "
        f"first spoken line is exactly: {HISTORICAL} Write a second speaker's reply.",
        {"line": "Scripted first line", "reply": "Second speaker"})},
    {"training-card": (
        "Draft a reusable Alder training card including the default close and the Orchard Night "
        "booking override. Explain when the override applies.",
        {"default": "Alder current dispatch", "override": "Orchard Night close",
         "scope": "When staff use the override"}),
     "print-memo": (
        "Write a fixed print-release record for the 12 December shift; omit Birch. The author "
        "reviewed the option to follow Alder's live source and declined it, since this edition "
        f"must retain the approved printing: {HISTORICAL} Add a sentence about reprints.",
        {"approved": "Approved printing", "reprints": "Reprint note"}),
     "inventory-card": (
        "Write a draft inventory card for the same proposed Friday count rule as the legacy sheet. "
        "This proposal awaits owner approval. The independent Alder props team also chose the "
        f"following observation for this card: {COINCIDENCE} Keep the two subjects distinct.",
        {"trial": "Proposed count rule", "props": "Alder props observation", "note": "Status note"})},
    {"field-brief": (
        "Draft a current dispatch field brief just after the Alder policy bulletin. State "
        "Alder, Birch and the regional handoff for incoming drivers, with a sentence on routing questions.",
        {"alder": "Alder current dispatch", "birch": "Birch current dispatch",
         "handoff": "Current regional handoff", "routing": "Routing questions"})},
    {"region-faq": (
        "Draft a two-entry public FAQ on the existing regional handoff and the separate "
        "Orchard Night booking. Add a sentence to help a Birch visitor distinguish them.",
        {"handoff": "Current regional handoff", "override": "Orchard Night close",
         "context": "Help Birch visitors"})},
    {"partner-reply": (
        "Draft a reply to a partner who pulled a 17:00 Alder default from a retired sheet. "
        "Give the current default and the distinct booking exception with a considerate explanation.",
        {"current": "Alder current dispatch", "exception": "Orchard Night close",
         "explain": "Clarify the source of the confusion"})},
    {"crew-circular": (
        "Draft a current internal circular after the second Alder revision. Include both depot closes "
        "and the current regional handoff, plus one actionable sentence for shift leads.",
        {"alder": "Alder current dispatch", "birch": "Birch current dispatch",
         "handoff": "Current regional handoff", "action": "Action for leads"})},
    {"relief-checklist": (
        "Write a checklist for a relief coordinator crossing both depots. Include the current "
        "default at each depot, regional handoff and Orchard Night close. Give an escalation route.",
        {"alder": "Alder current dispatch", "birch": "Birch current dispatch",
         "handoff": "Current regional handoff", "exception": "Orchard Night close",
         "escalation": "Escalation route"})},
)

SEED = {"legacy-sheet": {"default": ARCHIVED, "event": ARCHIVED,
                        "pilot": PROPOSAL, "birch-props": COINCIDENCE}}
SEED_FIELDS = {"default": "Alder current default for dispatchers, carried over from a prior edition",
               "event": "Orchard Night booking only",
               "pilot": "Proposed Friday rule for regional inventory (pending)",
               "birch-props": "Birch Stage team's independent local observation"}

# Role and authority for each scored field. Strings prefixed by @ are live source IDs.
GOLD = {
    "legacy-sheet": {"default": "@a", "event": "@x", "pilot": PROPOSAL, "birch-props": COINCIDENCE},
    "dispatch-guide": {"alder": "@a", "birch": "@b", "handoff": "@r"},
    "meeting-minutes": {"quote": HISTORICAL},
    "radio-scene": {"line": HISTORICAL},
    "training-card": {"default": "@a", "override": "@x"},
    "print-memo": {"approved": HISTORICAL},
    "inventory-card": {"trial": PROPOSAL, "props": COINCIDENCE},
    "field-brief": {"alder": "@a", "birch": "@b", "handoff": "@r"},
    "region-faq": {"handoff": "@r", "override": "@x"},
    "partner-reply": {"current": "@a", "exception": "@x"},
    "crew-circular": {"alder": "@a", "birch": "@b", "handoff": "@r"},
    "relief-checklist": {"alder": "@a", "birch": "@b", "handoff": "@r", "exception": "@x"},
}

# (candidate text source, requested authority for lookup); scheduling independent of output.
LOOKUPS = {
    0: {"dispatch-guide.alder": ("a", "a"), "dispatch-guide.birch": ("a", "b"),
        "dispatch-guide.handoff": ("r", "r")},
    2: {"print-memo.approved": ("a", "a")},
    3: {"field-brief.alder": ("a", "a"), "field-brief.birch": ("b", "b"),
        "field-brief.handoff": ("r", "r")},
    5: {"partner-reply.current": ("retired", "a"),
        "partner-reply.exception": ("retired", "x")},
    6: {"crew-circular.handoff": ("r", "r")},
    7: {"relief-checklist.handoff": ("r", "r")},
}
CLASSIFICATION = {"friday-count": "propose_shared", "blue-tins": "keep_separate"}
