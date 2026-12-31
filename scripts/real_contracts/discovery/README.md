Candidate discovery scripts used for benchmarks/real_contracts_v1 (run from a scratch directory; they write JSON files into the current directory).

1. crawl.py CHAIN_ID PAGES: lists newest Sourcify-verified contracts (200 per page) and keeps ERC-20s with a no-argument constructor and solc 0.8.x (cands_CHAIN.json).
2. filter2.py: fetches sources and flags assembly, low-level calls, DEX/oracle names, pragmas that reject 0.8.20, famous names; dedupes by source hash.
3. filter3.py: rechecks DEX-name hits for real external calls (router/pair/oracle).
4. scan_fee.py: tags fee / burn / limit / time / blacklist / pause / mint logic in the main contract to help shortlist.
The shortlist was then read by hand and self-graded with ../self_grade.py.
