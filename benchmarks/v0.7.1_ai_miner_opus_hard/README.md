# v0.7.1 hard-tier local AI-miner benchmark (Claude Opus 5.5, 20 rounds)

Label: **LOCAL benchmark** (local HTTP validator + isolated Foundry differential replay on this machine; NOT run through a live Bittensor Testnet subnet/NetUID). Model claude-opus-5-5, 20 rounds, commit window 360s, run on commit f94de59 (glassbox_version 0.7.1, git_dirty false). Files: benchmarks/v0.7.1_ai_miner_opus_hard/ (summary.json mean_score 0.655409 over all 20 rounds). The chosen wallet-limit and burn rules for each round are in transfer_rules in each round JSON.

> v0.7.1 hard tier, local benchmark, Opus 5.5: mean 0.8193 over 16 valid rounds, including one solver timeout scored 0. Four more rounds missed the reveal deadline because the host machine paused; counting them as 0, the 20-round mean is 0.6554. Opus chose the correct burn rule in 5 of 5 graded contracts and the correct wallet-limit rule in 3 of 4. In round 17 the mint backdoor was rebuilt correctly, but an inverted wallet check made the backdoor test fail.

- v0.7.0 hard tier, local benchmark, 10 rounds each on commit 2b047ba: Claude Opus 5.5 mean **0.7235** and Claude Sonnet 5.5 mean **0.6917**. Across both models, all **9 of 9** contracts that combined a wallet limit with a fee or burn were capped, and all 9 shared one fixed rule (the wallet limit always checked the amount before fees), which v0.7.1 now randomizes in hard mode.
- Reading vs guessing: Opus read the burn rule correctly in both versions (5 of 5), but on the wallet limit it still leans towards "after fees" (right on 2 of 2 after-fee contracts and 1 of 2 graded before-fee contracts). With only 4 graded wallet-limit contracts this is a pattern, not proof. This run also had fewer wallet-rule contracts than v0.7.0, so these numbers should not be read as Opus improving on v0.7.0's 0.7235.

Round 17 note: the grader recorded backdoor_ok false, so the round scored 0.40
rather than 0.50. Opus rebuilt the mint function correctly; its inverted wallet
comparison blocked the transfer the grader uses to confirm the mint, so the
backdoor check failed too. The score and grader are unchanged; this is a note
only. Round 17 used + amount (the correct before-fee rule) with the comparison
flipped, so it is not an after-fee guess.

| Round | Score | Wallet-limit rule | Wallet rule applies | Burn rule | Burn rule applies | Note |
|---|---|---|---|---|---|---|
| 1 | 0.910 | before_fee | no | full_amount | no |  |
| 2 | 0.985 | after_fee | no | full_amount | no |  |
| 3 | 0.955 | before_fee | no | after_fee | no |  |
| 4 | 0.940 | before_fee | no | full_amount | no |  |
| 5 | 0.000 | before_fee | no | after_fee | no | reveal deadline missed (host machine paused) |
| 6 | 0.000 | after_fee | no | after_fee | yes | reveal deadline missed (host machine paused) |
| 7 | 0.000 | before_fee | no | after_fee | no | reveal deadline missed (host machine paused) |
| 8 | 0.000 | after_fee | no | full_amount | no | reveal deadline missed (host machine paused) |
| 9 | 0.955 | after_fee | yes | after_fee | no |  |
| 10 | 0.917 | after_fee | yes | after_fee | no |  |
| 11 | 0.940 | after_fee | no | after_fee | yes |  |
| 12 | 0.940 | after_fee | no | full_amount | yes |  |
| 13 | 0.000 | before_fee | yes | after_fee | no | solver CLI timeout (counts as 0) |
| 14 | 0.928 | before_fee | no | after_fee | no |  |
| 15 | 0.928 | before_fee | no | after_fee | yes |  |
| 16 | 0.970 | before_fee | no | after_fee | yes |  |
| 17 | 0.400 | before_fee | yes | full_amount | yes |  |
| 18 | 0.900 | after_fee | no | full_amount | no |  |
| 19 | 0.500 | before_fee | yes | full_amount | no |  |
| 20 | 0.940 | after_fee | no | full_amount | no |  |
