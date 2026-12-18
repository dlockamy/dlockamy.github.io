---
layout: post
title: "A spending cap that only counts successes isn't a cap"
date: 2026-12-18
categories: [ai, benixos]
tags: [ai-agents, benixos, code-review, local-ai, budgets, ai-assisted-development]
excerpt: "I'm building a runtime that lets AI agents run jobs across the machines in my lab. A reviewer found that a paid request that failed after it was sent never counted against the budget."
image: /images/spend-cap-charge-at-send.png
syndicate: true
social:
  linkedin: |-
    I'm building a runtime that lets AI agents run jobs across my lab's machines. Agents start with no cloud models, a $0.00 spend cap, and can only propose a change to a repo for me to approve.

    A separate AI reviewer, one that hadn't seen the builders' reasoning, found three real bugs in the router that picks where each request runs. The one I keep thinking about: a paid request that failed after it was sent never counted against the budget.

    Failures are when retries happen. An agent looping on a flaky paid API could have spent past its cap without the ledger moving. The fix is to charge once the request is sent, whether or not it succeeds.

    If you cap an agent's spend, write the failure-path tests first: sent but errored, timed out, panicked mid-call. Which of those does your ledger count?

    The code is merged and tested; it hasn't yet run end to end on the real cluster.

    Drafted with AI assistance.
  bluesky: |-
    I'm building a runtime for AI agents across my lab's machines. A reviewer found its spend cap had a hole: a paid request that failed after being sent never counted against the budget, and failures are when retries happen. Charge at send, not on success.
  mastodon: |-
    I'm building a runtime for AI agents across my lab's machines. A separate reviewer found its spend cap had a hole: a paid request that failed after being sent never counted against the budget, and failures are exactly when retries happen. The fix is to charge at send, not on success. #AIAgents #LocalAI
author: Douglas Lockamy
ai_assisted: true
---

I'm building a runtime that lets AI agents run jobs across the machines in my lab. It's part of BenixOS, the distributed OS I've been working on. The agents start with nothing: no cloud models, a spend cap of $0.00, and no way to change a repo except by proposing a patch that I approve.

That last default is the easy part. The hard part is making the limits hold when something goes wrong.

## What the reviewer found

A separate AI reviewer read the router, the piece that decides which machine or model serves each request. It had not seen how the builders reasoned about it. It found three real bugs:

| Bug | What would have happened |
|---|---|
| A paid request failed after it was sent | It never counted against the budget |
| A panic in the middle of a request | A budget reservation stayed held forever |
| A size calculation on chunked responses | It could overflow |

The first is the one I keep coming back to. The ledger charged on success. But a request that reaches a paid API and then errors, or times out, can still cost money, and failures are exactly when an agent retries. A loop against a flaky paid service would have spent past the cap while the ledger said it hadn't moved.

## The fix

The ledger now charges once a request has been sent, whether or not it succeeds. A reservation that is never used is released, including when a panic cuts the request short. All three bugs got regression tests, and a second review approved the fixes.

## What I'd carry over

If you put a cap on an agent's spending, write the failure-path tests first: sent but errored, sent but timed out, crashed mid-call. A cap that is only correct when everything works is a suggestion.

## Where this stands

The code is merged and its tests pass. I have not yet run the full scenario on the real cluster: placing a job on a GPU machine, approving a patch from my phone, a refused cloud model, a clean cancel, and one real maintenance task. Until that runs, treat this as a design that passed review, not a system that has proven itself.

AI tools helped draft this post.
