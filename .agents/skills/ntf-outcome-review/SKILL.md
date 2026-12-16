---
name: ntf-outcome-review
description: Review NTF changes against observable product value and upstream maintainability.
---
Read product principles, relevant spec and actual diff. Before implementation and in compact precommit review assess PASS/GAP/N/A/NOT VERIFIED: user problem and outcome; simpler upstream/config alternatives; correctness and regressions; minimal patch surface / overlay; no data loss, secrets, unsafe paths or duplicate upstream; reproducible exact delta/toolchain; cost of future upstream updates; failure/rollback scenarios. For governance/tooling use workflow outcome, not fictional user feature. GAP in required behavior blocks DONE; NOT VERIFIED is not PASS. Distinguish static from execution. No new reports/queues just for this skill.
