---
layout: post
title: "Three CI Tools on One Host"
date: 2026-12-21
categories: [devops, ci-cd]
tags: [jenkins, github-actions, harness, ci-cd, benchmarks, self-hosted]
excerpt: "A translation table for Jenkins users reading GitHub Actions and Harness, then numbers from running all three on one machine: a toy service, and a real 24-minute Rust CI."
author: Douglas Lockamy
ai_assisted: true
# syndicate: [linkedin, bluesky, mastodon]   # opt-in; uncomment to cross-post on merge
social:
  linkedin: |-
    If you know Jenkins, you know most of GitHub Actions and most of Harness. Stages, steps, commands. The defaults differ.

    I put all three on one machine and ran the same checks: a toy service, then the real CI of a 16-crate Rust workspace. On the toy, Harness trailed by about 16 s. On the real 24-minute CI it was within 2% of Jenkins, and the biggest gap (35%) was a cache, not an engine.

    Plus a translation table, and a list of what it took to get each one running.

    One home-lab host, small samples, all stated. Not a verdict.
  bluesky: |-
    Ran Jenkins, GitHub Actions runners and Harness on one machine. Toy service: Harness trailed by ~16 s. Real 24-min Rust CI: Harness within 2% of Jenkins; the 35% gap was a cache, not an engine. Table, numbers and caveats in the post.
  mastodon: |-
    Ran Jenkins, GitHub Actions runners and Harness on one machine. Toy service: Harness trailed by ~16 s. Real 24-min Rust CI: Harness within 2% of Jenkins; the 35% gap was a cache, not an engine. Table, numbers and caveats in the post.
---

If you know Jenkins, you already know most of GitHub Actions and most of Harness. Pipelines have stages, stages have steps, and steps run commands. The nouns change; the shape doesn't.

This post is a map for reading the other two with Jenkins eyes, followed by what I measured when I ran all three on one machine. It is not a verdict. Each tool makes different things the easy path.

**Scope.** I've used Jenkins for about a decade and Harness at work for about a year and a half. The numbers below come from somewhere else: one 6-vCPU VM in my home lab, built and driven with an AI coding assistant. They describe that setup, not the tools in general. Each claim carries its sample size.

The versions were Jenkins 2.580.3 LTS with a permanent agent, the GitHub Actions runner 2.339.1 on a self-hosted runner, and Harness (hosted control plane) with delegate 26.11.90508 and Docker Runner 0.1.34, so builds ran on my machine. I checked the Harness details against its current documentation. The Actions column comes from running it in these tests, not from a fresh read of GitHub's docs.

## The translation table

| In Jenkins | In GitHub Actions (self-hosted runner) | In Harness |
|---|---|---|
| `Jenkinsfile` (Groovy) | Workflow YAML in `.github/workflows/` | Pipeline YAML, inline in Harness or in Git |
| `stage` and `steps` | `job` and `steps`; jobs run in parallel unless `needs:` | `stage` and `step`, sequential by default |
| `sh 'cmd'` | `run:` | A `Run` step with `command` and `shell` |
| `agent { docker { image } }` | `container:` on the job | `image` and a `connectorRef` on the step |
| `agent { label }` | `runs-on:` with the runner's labels | Build infrastructure on the stage: `platform` and `runtime` |
| `credentials('id')` | `${{ secrets.NAME }}` | `<+secrets.getValue("id")>` |
| `environment {}` | `env:` at workflow, job or step | Variables at pipeline, stage and step level |
| `matrix {}` | `strategy.matrix` | `strategy: matrix`, with `maxConcurrency` |
| `triggers { cron, pollSCM }` | `on:` push, pull request, schedule, manual | Triggers: webhook, scheduled, artifact, manifest |
| Shared library | Reusable workflow or composite action | Template (step, stage or pipeline) |
| Plugin Manager | Marketplace actions (I pin them by commit SHA) | Built-in step types, connectors and plugins |
| Folder | Repository, inside an organization | Project, inside an organization, inside an account |
| Node or agent | The runner: a process on your machine | The Delegate, plus a Docker Runner for local builds |

The reuse and folder rows are my reading. Harness's own Jenkins guide maps shared libraries to plugins instead.

## The same stage, three ways

```groovy
stage('Test') {
  agent { docker { image 'golang:1.22' } }
  steps { sh 'go test ./...' }
}
```

```yaml
jobs:
  test:
    runs-on: [self-hosted, linux, x64]
    container: golang:1.22
    steps:
      - uses: actions/checkout@<full commit sha>
      - run: go test ./...
```

```yaml
- stage:
    name: Test
    identifier: test
    type: CI
    spec:
      cloneCodebase: true
      execution:
        steps:
          - step:
              type: Run
              name: go test
              identifier: go_test
              spec:
                connectorRef: my_docker_hub
                image: golang:1.22
                shell: Bash
                command: go test ./...
      platform:
        os: Linux
        arch: Amd64
      runtime:
        type: Cloud
        spec: {}
```

The Harness version is the longest because it states where the stage runs and what it clones. Jenkins and Actions have defaults for both. The pipelines for the toy service below, the stage script and every script behind the numbers are in the [bake-off repository](https://github.com/clusterzer0/ci-bakeoff). All three pipelines ran.

## What changes with the defaults

- **Pipelines are data, not code.** A Jenkinsfile is Groovy, so it can loop. Actions and Harness are YAML with a schema, so logic goes in a shell script inside a step. Jenkinsfiles that are mostly `sh` calls translate cleanly; ones that are mostly Groovy get rewritten.
- **Where the definition lives.** An Actions workflow always lives in the repo. A Harness pipeline can live in Harness (inline) or in Git (`.harness/`), but triggers stay in Harness and sync defaults to one way.
- **What dials home.** A Jenkins controller waits for webhooks and agents. An Actions runner and a Harness delegate both poll out to their service. In my tests nothing needed to be inbound on my network for either.
- **Where builds run.** Jenkins asks which agent. Harness asks which build infrastructure per stage: its hosted Cloud, your Kubernetes, a local runner, or VMs. On Harness Cloud each stage gets a fresh VM, so `cleanWs()` has no job and every stage needs its own dependencies.
- **Reuse.** Shared libraries, reusable workflows and templates all do it differently. A Harness remote template in another repo must be on that repo's default branch, a different failure mode from a library pinned to a tag.
- **Policy and deployment.** Harness ships Open Policy Agent rules and a service-and-environment model that I'd build by hand on Jenkins. On GitHub's Free plan, protecting a branch on a private repo returned an error asking me to upgrade.

At home my Jenkins equivalents are conventions: a shared Jenkinsfile skeleton and one credential ID every pipeline agrees on. Conventions are cheap and flexible. Enforced policy costs setup and pays off as more teams share the platform. With one person it didn't.

## What I measured

All three ran on one VM (6 vCPU, 16 GiB) on a dual Xeon E5-2620 v3 at 2.4 GHz. One run at a time. Each round ran the three tools in a fresh random order, so drift over the day lands on all of them. I recorded the VM's CPU steal each run, at most 0.6%.

### A toy service

A small Rust web service with seven stages (lint, test, build an image, deploy to staging, smoke test, deploy to production, smoke test). All three tools called the same stage script, so the build work is identical by construction and only the orchestration differs. That deliberately skips each tool's own caching, and it is not how a Harness user would write a pipeline.

| Seconds, median | Actions | Jenkins | Harness |
|---|---|---|---|
| Warm run (6 rounds) | 23.5 | 22.4 | 41.0 |
| Cold run (4 rounds) | 88.0 | 83.8 | 102.0 |
| Warm, paired against Actions in the same round | — | −1.1 | +16.4 |
| Time beyond the script itself (warm) | 11.4 | 6.2 | 26.3 |
| One empty step, platform cost | under 0.1 | 0.43 | 1.67 (local), 2.00 (Harness Cloud) |
| Push to run start (5 pushes) | 1.2 | 30.4 (polling) | 1.7 |
| Idle memory | 127 MiB | 677 MiB | 1.16 GiB plus 32 MiB |

- **Actions and Jenkins tied. Harness was slower in every paired round.** Its script time was the same (13.6 s against 12.2 s warm); the gap is overhead.
- **The overhead is per step.** An empty step cost 1.67 s on my local runner, and 2.00 s on Harness's own hosted runtime, so it is not my setup. Hosted stages also needed 28 s to start a VM.
- **Batching recovers about half.** Putting all seven stages into one step saved 8.4 s per warm run (four paired rounds).
- **Triggering differs in kind.** Actions and Harness started within 2 s of a push. Jenkins had no inbound path from GitHub in my setup, so it polled every minute: 5.6 to 63.7 s over five pushes.
- **Failures behaved the same.** All twelve injected failures (four per tool) ended red. In a separate one-off run per tool I checked that a failed production smoke test restores the previous release, by comparing the production commit before and after.

### A real repository

The toy hides the cost that matters. I also ran the CI of a private Rust workspace of 16 crates and about 145 locked dependencies. Its CI is three checks: formatting, lints and tests in debug and release, a build on an older compiler, and a dependency audit. One run takes about 24 minutes.

Each tool ran its own definition. For Jenkins and Actions that is the project's real Jenkinsfile and workflow, edited only to drop two stages that need the host's Docker and to point at my runner. For Harness I wrote the pipeline the way its docs suggest: a clone through a connector and three container steps.

| Wall clock, seconds | Runs | Result |
|---|---|---|
| Jenkins, no cache by the Jenkinsfile's own design | 3 | 1436 (1436 to 1437) |
| Harness, local runner, no cache | 2 | 1460 (1439 to 1482) |
| Actions, cache restored | 3 | 935 (899 to 968) |
| Actions, first run, nothing cached | 1 | 1501 |

- **The per-step cost disappears at this size.** Harness was within 2% of Jenkins: three steps at about 1.7 s is noise against 1,000 seconds of compiling.
- **Jenkins and Harness tied because they did the same thing**: a fresh container, a toolchain install and a build from scratch, every run.
- **Actions with a cache was 35% faster, and that is not the engine.** Its main stage ran 285 s shorter and its older-compiler stage 132 s shorter, mostly from the restored build directory; about 19 s of each is the toolchain install the Jenkins container repeats every run. The runner's home directory also still held the audit tool from earlier attempts, so that check took 2 s against about 180 s of building it from source.
- **Even without the audit check, Actions with a cache was about 26% faster** (933 s against 1258 to 1273 s).
- **The uncached first Actions run was the slowest** (1501 s). Saving the cache took 302 s, because the project's workflow uploads its build directory to GitHub's cache from my home connection. That pays back (about 290 s net per later run, after the 65 s to restore it), but a workflow written for hosted runners is not free on a self-hosted one.

### What the numbers do not say

- **Not a ranking.** One host, one team's repos, two to six runs per cell. Treat each figure as a lead, not a result.
- **Different isolation.** Jenkins ran on a separate agent, Actions as an unprivileged user on the host, Harness in containers.
- **Caching was not compared fairly, because the tools differ in what they offer.** Harness's docs say Cache Intelligence is supported on its Cloud and Kubernetes infrastructure, "not supported on local (self-managed) build infrastructure", and its fully supported tools do not include Rust. I did not test it.
- **Not measured:** more than one runner or executor, queueing under load, parallel stages, upgrades, cost, and the two stages I removed.
- **Jenkins's three real-repo runs agreed within a second** (1436, 1437, 1436). That is what a no-cache build on a quiet host does, not a guarantee.

## What it took to get each one running

None of these is a verdict on a tool. They are the distance between a definition written for one environment and running it in another.

- **Actions** needed what its hosted images assume: a default Rust toolchain, `~/.cargo/bin` on the runner's `PATH`, and a real `/usr/bin/env`. My host's Ubuntu 26.04 ships Rust coreutils, where `env` is a symlink, and one test in the project refused it. Three runs were thrown away before the first valid one.
- **Jenkins** needed two plugins for the project's Jenkinsfile and a permanent agent. The Jenkinsfile skips builds whose head commit says `[skip ci]`; mine did, so the first build was correctly `NOT_BUILT`. A job defined in configuration as code on first boot did not appear until a second restart.
- **Harness** ran step containers as root, and the project's tests behave differently as root. Its `runAsUser` sets only the user ID, not the group, so I dropped privileges inside each step with `setpriv`. Two runs failed first. Step names cannot contain parentheses, and an SSH-backed GitHub connector needs a PEM key.
- **Security, Harness local runner:** its API on port 3000 has no authentication (its own log says "RUNNING IN INSECURE MODE") and starts containers, so I firewalled it. Three of its four helper downloads publish no checksum.

## Something I'd revisit

In my earlier post about my home setup I said Harness's managed runners start clean, which cost me Rust compile time. Harness's docs describe Cache Intelligence, Docker layer caching and Test Intelligence. The real-repo result shows why that matters: with a restored cache, the same compiler on the same machine was 35% faster.

I still haven't tested those features on a Rust workload. If cold builds were your reason for leaving Harness, or for not trying it, re-check, and note that Cache Intelligence is for its hosted and Kubernetes infrastructure.

## Running both for a while

You don't have to cut over. A Harness CD stage can run a Jenkins job through a Jenkins connector and capture its outputs. The docs mark that step Beta and gated behind enablement. I did not test it.

Start with the smallest repo, and audit before you convert. A mechanical translation copies every odd corner of the old pipeline into the new one.

## A first hour

1. Pick your smallest Jenkinsfile.
2. Map each directive with the table. Mark every row that has no home.
3. Decide where the definition lives, and where the build runs.
4. Run it once and look at where the time goes: start-up, clone, cache, the work itself.
5. Count the unmarked rows.

That count is your real migration cost. It is usually shared libraries, Groovy logic and plugins. In my tests the first run also cost several attempts of environment fixes, whichever tool it was.

## Questions that decide it

- **Who owns the control plane?** Jenkins is yours. Actions and Harness are hosted services; Harness also documents a self-managed edition.
- **Do your pipelines need arbitrary code, or shared conventions?**
- **How long are your builds?** Per-step overhead matters on a 25-second pipeline and disappears on a 24-minute one.
- **Where does your cache live, and who pays to move it?** In my real-repo test it was the largest single factor.
- **Can your network accept an inbound webhook?** If not, one tool polled in my setup and the other two did not need it.
- **How many teams share the platform?** Policy and templates pay off with more of them.

If you've moved a pipeline in either direction, I'd like to hear which row of the table had no home.

**Measurements:** the scripts and the CSVs behind every number are in the [bake-off repository](https://github.com/clusterzer0/ci-bakeoff). The raw payloads and the real project's pipelines are not published: they hold account identifiers and a private project's CI output. **Sources** (Harness documentation, read 2026-11-21 unless noted): [Migrate from Jenkins CI](https://developer.harness.io/continuous-integration/use-harness-ci/migrate-to-harness-ci/migrating-from-jenkins) · [CI key concepts](https://developer.harness.io/continuous-integration/new-to-harness-ci/key-concepts) · [Harness Cloud build infrastructure](https://developer.harness.io/continuous-integration/use-harness-ci/use-harness-ci/set-up-build-infrastructure/use-harness-cloud-build-infrastructure) · [Set up a local runner build infrastructure](https://developer.harness.io/continuous-integration/use-harness-ci/use-harness-ci/set-up-build-infrastructure/define-a-docker-build-infrastructure) (2026-12-19) · [Cache Intelligence](https://developer.harness.io/docs/continuous-integration/use-ci/caching-ci-data/cache-intelligence) (2026-12-19) · [Git Experience overview](https://developer.harness.io/harness-platform/use-harness-platform/git-experience/git-experience-overview) · [Remote pipeline templates](https://developer.harness.io/harness-platform/use-harness-platform/templates/create-a-remote-pipeline-template) · [CI Intelligence](https://developer.harness.io/continuous-integration/use-harness-ci/use-harness-ci/harness-ci-intelligence) · [Policy as Code](https://developer.harness.io/harness-platform/use-harness-platform/governance/policy-as-code/harness-governance-overview) · [Environments](https://developer.harness.io/continuous-delivery/use-continuous-delivery/cd-building-blocks/environments/environment-overview) · [Run Jenkins jobs in CD pipelines](https://developer.harness.io/continuous-delivery/use-continuous-delivery/cd-building-blocks/cd-steps/builds/run-jenkins-jobs-in-cd-pipelines)

AI tools helped draft this post. I edited it and I stand behind it.
