---
layout: post
title: "Three CI Tools on One Host"
date: 2026-12-21
categories: [devops, ci-cd]
tags: [jenkins, github-actions, harness, ci-cd, benchmarks, self-hosted]
excerpt: "I put Jenkins, GitHub Actions runners and Harness on one machine: a translation table for Jenkins users, then what the numbers said on a small service and on a real 24-minute Rust build."
author: Douglas Lockamy
ai_assisted: true
# syndicate: [linkedin, bluesky, mastodon]   # opt-in; uncomment to cross-post on merge
social:
  linkedin: |-
    I wanted to know how much of a Jenkins host GitHub Actions self-hosted runners could replace, so I put Jenkins, Actions and Harness on one machine and timed them.

    On a small service, Harness added about 16 seconds of per-step overhead. On the real 24-minute CI of a Rust project it landed within 2% of Jenkins, and the biggest difference was a cache.

    The post has a translation table for Jenkins users, the numbers, and what it took to get each tool running. One home-lab VM and small samples, so treat them as leads.
  bluesky: |-
    Put Jenkins, GitHub Actions runners and Harness on one machine. Small service: Harness added about 16 s of per-step overhead. Real 24-minute Rust CI: within 2% of Jenkins, and a cache made the biggest difference. Translation table, numbers and setup pain in the post.
  mastodon: |-
    Put Jenkins, GitHub Actions runners and Harness on one machine. Small service: Harness added about 16 s of per-step overhead. Real 24-minute Rust CI: within 2% of Jenkins, and a cache made the biggest difference. Translation table, numbers and setup pain in the post.
---

I started with a practical question: how much of a Jenkins host could GitHub Actions self-hosted runners replace? Harness was already on my list, since I use it at work and tried it at home, so I added it. Opinions are cheap, so I put all three tools on one machine and timed them.

This post has two halves. The first is a map for reading Actions and Harness with Jenkins eyes. The second is what I measured, first on a small service and then on the real CI of a Rust project.

One caution before any numbers. It was a single VM in my home lab, with two to six runs per measurement, built and run with an AI coding assistant. Treat every figure as a lead, not a result. I checked the Harness details against its current docs. The Actions column comes from using it in these tests, not from a fresh read of GitHub's docs.

## The map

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
| Plugin Manager | Marketplace actions (pin them by commit SHA) | Built-in step types, connectors and plugins |
| Node or agent | The runner: a process on your machine | The Delegate, plus a Docker Runner for local builds |

The reuse row is my reading. Harness's own Jenkins guide maps shared libraries to plugins instead.

Here is the same test stage written three ways:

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

Harness is the longest because it says where the stage runs and what it clones, where Jenkins and Actions fill in defaults. A few defaults differ in ways that matter more than syntax.

A Jenkinsfile is Groovy, so it can loop and branch. Actions and Harness are YAML with a schema, so anything clever goes into a shell script inside a step. A Jenkinsfile that is mostly `sh` calls translates cleanly. One that is mostly Groovy gets rewritten.

Where the definition lives differs too. An Actions workflow always sits in the repo. A Harness pipeline can live inside Harness or in Git, but its triggers stay in Harness, and syncing to Git runs one way unless you change it.

The difference with the biggest practical effect is who calls whom. A Jenkins controller waits for webhooks and for agents to connect. An Actions runner and a Harness delegate both call out to their service, so nothing had to be open inbound on my network for either. GitHub had no way to reach my Jenkins, so it polled once a minute.

Then there's where builds run. Jenkins asks which agent. Harness asks which build infrastructure, per stage: its hosted cloud, your Kubernetes, a local runner or VMs. On the hosted cloud every stage gets a fresh VM, so `cleanWs()` has no job and each stage reinstalls its dependencies.

## A small service

I wrote a small Rust web service with seven stages: lint, test, build an image, deploy to staging, smoke test, deploy to production, smoke test again. All three tools called the same stage script, so the work is identical and only the orchestration differs. That deliberately skips each tool's own caching, and it isn't how a Harness user would write a pipeline. More on that below.

Every round ran the three tools one at a time, in a fresh random order, on a VM with 6 vCPUs and 16 GiB. The versions were Jenkins 2.580.3 with a permanent agent, the Actions runner 2.339.1, and Harness with a local delegate (26.11.90508) and Docker Runner (0.1.34), on Ubuntu 26.04. I recorded the VM's CPU steal each run, and it stayed under 0.6%.

| Seconds, median | Actions | Jenkins | Harness |
|---|---|---|---|
| Warm run (6 rounds) | 23.5 | 22.4 | 41.0 |
| Cold run (4 rounds) | 88.0 | 83.8 | 102.0 |
| One empty step | under 0.1 | 0.43 | 1.67 local, 2.00 hosted |
| Push to run start (5 pushes) | 1.2 | 30.4 | 1.7 |
| Idle memory | 127 MiB | 677 MiB | 1.16 GiB plus 32 MiB |

Actions and Jenkins finished in about the same time. Harness was slower in every paired round, by about 16 seconds on a warm run that takes 23.5. Its script time matched the others, so the gap isn't the work. It's overhead on each step: an empty step cost 1.67 seconds on my local runner and 2 seconds on Harness's own hosted runtime, against 0.43 for Jenkins and under 0.1 for Actions.

The hosted number tells me this isn't a quirk of my setup. Putting all seven stages into one step won back about half the gap, 8.4 seconds per warm run.

A push to GitHub started an Actions run in about a second and a Harness run in under two. Jenkins, polling, took anywhere from 6 to 64 seconds. I also injected 12 failures at known stages. All of them ended red, and when a bad deploy hit the production smoke test, each tool put the previous release back.

## A real project

A small service hides the cost that matters, so I also ran the CI of a private Rust workspace with 16 crates and about 145 dependencies. Its CI is three checks: formatting, lints and tests in debug and release; a build on an older compiler; and a dependency audit. One run takes about 24 minutes.

Each tool ran its own version of those checks. For Jenkins and Actions that's the project's real Jenkinsfile and workflow, with two stages that need the host's Docker taken out. For Harness I wrote the pipeline the way its docs suggest: a clone through a connector and three container steps.

| Wall clock, seconds | Runs | Result |
|---|---|---|
| Jenkins, no cache by the Jenkinsfile's own design | 3 | 1436 (1436 to 1437) |
| Harness, local runner, no cache | 2 | 1460 (1439 to 1482) |
| Actions, cache restored | 3 | 935 (899 to 968) |
| Actions, first run, nothing cached | 1 | 1501 |

The per-step cost vanished. Harness landed within 2% of Jenkins, because three steps at 1.7 seconds is nothing next to a thousand seconds of compiling. Those two tied for a simple reason: both start a fresh container and build from scratch every run, which is how this project's Jenkinsfile is written on purpose.

The big gap is the cache. With its cache restored, Actions finished 35% faster. That isn't Actions being a better engine. Part of it is the restored build directory. Part of it is that my runner's home directory still had the audit tool installed from earlier attempts, so that check took 2 seconds instead of about three minutes. Take the audit out of every run and Actions is still about a quarter faster.

The first Actions run, with nothing cached, was the slowest of all at 1501 seconds. Saving the cache took five of those minutes, because the project's workflow uploads its build directory to GitHub from my home connection. It paid for itself on later runs, about 290 seconds each after the time to restore it. That workflow was written for GitHub's hosted runners, and it isn't free on your own.

## Getting each one running

None of this is a verdict on a tool. It's what it cost to run a definition written for one environment in another.

Actions needed what GitHub's hosted images quietly assume: a default Rust toolchain, `~/.cargo/bin` on the runner's PATH, and a real `/usr/bin/env`. My VM runs Ubuntu 26.04, which ships Rust coreutils, where `env` is a symlink, and one test in the project refused it. Three runs went in the bin before the first valid one.

Jenkins needed a couple of plugins and a permanent agent. The project's Jenkinsfile skips any build whose last commit says `[skip ci]`. Mine did, so the first build ended `NOT_BUILT`.

Harness took the most work. Its step containers run as root, and the project's tests behave differently as root. `runAsUser` sets only the user ID, not the group, so I ended up dropping privileges inside each step with `setpriv`. Two runs failed first. Smaller things: step names can't contain parentheses, and an SSH-backed GitHub connector wants a PEM key.

The local runner's API on port 3000 has no authentication (its own log says "RUNNING IN INSECURE MODE") and starts containers, so I put a firewall in front of it.

## What I'd take from it

The tool mattered less than I expected, and the cache mattered more. On a 24-minute build the per-step overhead disappeared and caching decided the result. On short pipelines with many steps, Harness's per-step cost is real and worth batching around. If nothing outside can reach your network, Actions and Harness both work with nothing open, while Jenkins needs a way in or it polls.

If you're moving a pipeline, take your smallest Jenkinsfile, map it with the table, and count the rows with no home. They're usually shared libraries, Groovy logic and plugins, and that count is your real migration cost.

## What I didn't test

This is one host, one set of repos and small samples. The tools also ran with different isolation: Jenkins on a separate agent, Actions as an unprivileged user on the host, Harness in containers. I didn't try more than one runner or executor, queueing under load, parallel stages, upgrades or cost.

I also haven't tried Harness's caching. Its docs say Cache Intelligence runs on Harness Cloud and Kubernetes and is "not supported on local (self-managed) build infrastructure", and Rust isn't on its list of fully supported tools. In [an earlier post](/posts/2026/05/13/harness-to-jenkins-part-1/) I said Harness's managed runners start clean, which cost me Rust compile time. After seeing what a restored cache did here, that's the first thing I'd re-test.

The scripts, pipelines and CSVs behind every number are in the [bake-off repository](https://github.com/clusterzer0/ci-bakeoff). The raw logs and the real project's pipelines aren't, because they hold account identifiers and a private project's output.

**Sources** (Harness documentation, read 2026-11-21 unless noted): [Migrate from Jenkins CI](https://developer.harness.io/continuous-integration/use-harness-ci/migrate-to-harness-ci/migrating-from-jenkins) · [CI key concepts](https://developer.harness.io/continuous-integration/new-to-harness-ci/key-concepts) · [Harness Cloud build infrastructure](https://developer.harness.io/continuous-integration/use-harness-ci/use-harness-ci/set-up-build-infrastructure/use-harness-cloud-build-infrastructure) · [Git Experience overview](https://developer.harness.io/harness-platform/use-harness-platform/git-experience/git-experience-overview) · [Set up a local runner build infrastructure](https://developer.harness.io/continuous-integration/use-harness-ci/use-harness-ci/set-up-build-infrastructure/define-a-docker-build-infrastructure) (2026-12-19) · [Cache Intelligence](https://developer.harness.io/docs/continuous-integration/use-ci/caching-ci-data/cache-intelligence) (2026-12-19)

AI tools helped draft this post. I edited it and I stand behind it.
