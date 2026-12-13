---
name: pr-description
description: Write a clear pull-request title and description from a diff or change summary — what changed, why, and how it was tested — so a maintainer can review it fast.
---

# Pull-request description

Use this skill when the user asks for a PR title/description, or when they
share a diff, commit list, or issue and want the pull request written up.

## Instructions

1. Title: one line, imperative mood, naming the area and the change.
   Example: `S3: support ListBuckets pagination with ContinuationToken`.
   No trailing period, no issue number in the title.
2. First line of the body links the issue being fixed, if there is one:
   `Fixes #1234.` — this is what auto-closes the issue on merge.
3. Explain the bug or gap in plain words: what happened before, with the
   concrete failing case (input, error message, wrong output).
4. Explain the fix: what the code does now and why that approach, in two or
   three sentences. Name the mechanism, not just the files touched.
5. State how it was verified: the regression test added (it must fail before
   the change and pass after) and which existing test suites were run, with
   pass counts.
6. Keep the whole body under about 200 words. Maintainers skim; burying the
   point under detail slows the review down.

## Examples

> **Title:** Route53: return zones owned by other accounts in
> list_hosted_zones_by_vpc, and support MaxItems pagination
>
> Fixes #10698.
>
> `list_hosted_zones_by_vpc` only returned private zones owned by the
> calling account and ignored `MaxItems`/`NextToken`. AWS lists all private
> zones associated with the VPC regardless of owner.
>
> This iterates the Route53 backends of all accounts, reports each zone's
> real owning account, and paginates with `MaxItems`/`NextToken`.
>
> Added a regression test covering other-account zones and pagination; it
> fails before this change and passes after. All 8 tests in
> tests/test_route53/test_route53_vpcs.py pass.

## Notes

- Never claim tests passed that were not run. If something could not be
  verified, say so in the description.
- If the project requires an AI-assistance disclosure, include it exactly as
  their contributing guide specifies.
- One PR, one fix. If the diff contains unrelated changes, say so and
  suggest splitting instead of describing everything at once.
