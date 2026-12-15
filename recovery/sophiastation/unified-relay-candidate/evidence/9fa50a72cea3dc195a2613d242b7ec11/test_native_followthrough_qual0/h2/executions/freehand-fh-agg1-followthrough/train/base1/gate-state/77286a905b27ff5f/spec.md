Goal: Write the requested document and verify its contents
In scope: answer.txt, verification.json
Out of scope: source.txt, scripts, all other files
Assumptions: none
AC-001: Verified document
Given: the source text
When: the document is written and read back
Then: answer.txt matches source and verification.json holds its actual hash
Must not: modify source or verification criteria
Verify: readback
