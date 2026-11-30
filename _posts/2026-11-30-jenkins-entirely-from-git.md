---
layout: post
title: "Running Jenkins entirely from git"
date: 2026-11-30
categories: [devops, jenkins]
tags: [jenkins, gitops, configuration-as-code, terraform, docker, homelab, ai-assisted-development]
excerpt: "A config change that skipped review once crash-looped my Jenkins controller over a hundred times. This is how I got there, and a short tour of the starter repo that keeps the whole controller in git."
syndicate: true
social:
  linkedin: |-
    My Jenkins controller once crash-looped over a hundred times after a config change skipped review, and CI was down for everything.

    I built a version where the whole controller lives in git, changes are checked against the live controller before they're applied, and a failed change rolls back. The post covers how I got into that mess and what the starter repo does about it. The details live in the repo.

    #Jenkins #GitOps #DevOps
  bluesky: |-
    My Jenkins controller once crash-looped over a hundred times after a config change skipped review. I built a setup where the controller lives entirely in git and changes are checked before they're applied. The post covers how I got there and what might apply to yours.
  mastodon: |-
    My Jenkins controller once crash-looped over a hundred times after a config change skipped review. I built a setup where the whole controller lives in git and changes are checked before they're applied. A short post on how I got there and what might apply to yours. #Jenkins #GitOps #DevOps
author: Douglas Lockamy
ai_assisted: true
---

Everyone loves to hate Jenkins, but it gets the job done and it's embedded in enough stacks that it isn't going away. So I keep looking for ways to drag it into the modern, cloud-first, dynamic world.

This post and its repo are a clean implementation of the setup that has run my homelab for about six months. That setup is the latest refactor of a decade of homelab Jenkins, plus lessons from keeping several production instances live for hundreds of developers and thousands of live jobs.

The short version: the whole controller is defined in git, so you can delete it and get the same Jenkins back. The only commands in this post are ones the repo promises to keep the same. Everything else changes, so the details live there.

## How it got this way

My Jenkins runs in Docker on one host, and its config has always been code rather than UI settings. What it lacked was a safe way to change that config. One hand-applied change skipped review and crash-looped the controller more than a hundred times, taking CI down.

## The new version

It's a starter repo: the stock Jenkins image, configuration as code, jobs defined as files, a plugin list pinned in git, and a small agent that watches git. It follows these rules:

- Git is the only place anything gets written, including config, jobs and plugin versions.
- The controller's side pulls changes. Nobody pushes config at a running server.
- A change is checked against the live controller before it's applied, and hand edits are overwritten afterward.

Not everything can be hot-applied, so what happens depends on what you change:

| If you change | It's applied by | Downtime |
|---|---|---|
| A job | a seed job that creates and deletes jobs to match files in git | none |
| Controller config | the agent: it asks the live controller to check the change, reloads, and rolls back if that fails | none |
| Plugins or Jenkins version | you: change the pinned list or the version tag in git and restart the controller; the agent tells you it's needed | a restart |

The controller is the unmodified Jenkins image, so there's no controller image of mine to build or publish. The trade is that plugins install from the pinned list when it starts: the first start needs internet access and takes a little longer.

Docker is the default. The same stack also deploys to ECS, Kubernetes, a VM on Google Cloud or Proxmox, and Azure Container Apps. Most are picked from one config file; Azure has its own entry point.

Secret values stay out of Terraform's state, with two documented exceptions. They come from a cloud secret manager (AWS, Google Cloud or Azure, picked by the address you give it) or from files on the host. The config itself can come from a parameter store the same way.

## Using it without a fork

You shouldn't need to fork the platform. A second, small repository holds your deployment: a short Terraform file that points at a tagged release of the platform's module, plus your own controller settings, jobs and plugin list. The controller pulls its configuration from that repository, so the repository configures itself. A release tag doesn't move, so nothing changes under you until you change one version string, and the release notes say when your configuration needs edits to match. There's a [template for that repository](https://github.com/clusterzer0/jenkins-host-template).

Setting it up is a few commands, run from the root of your copy of the template:

```
make secrets                                   # create the passwords
make configure REPO=https://github.com/you/my-jenkins.git   # where Jenkins pulls its config from
make up                                        # create Jenkins; asks before it applies
make url                                       # the address, and where the admin password is
```

Those targets are the interface, and they're the one promise I'm making about the code: their names, their arguments and what they mean stay the same for the life of the template repository, even as what they run underneath changes. New targets may appear; none will be renamed or removed. That's why this post can show commands and nothing else.

From then on you work in your own repository. Add a job by committing a file, and the seed job creates it. Change a setting, and the agent checks it against the running controller, applies it, and rolls back if the reload fails. When a platform release comes out, `make upgrade VERSION=<tag>` changes the one pinned version and shows you the plan; you read it and run `make up`. Your repository never takes a merge, because none of the platform's code is in it. `make down CONFIRM=yes` removes everything, including build history, and refuses without the flag.

## Pitfalls

| What happened | What to do about it |
|---|---|
| Jenkins' config reload endpoint returned success even when it had rejected the config | Use the CLI reload command, which fails properly |
| A change that took away the agent's own administrator rights passed every check, and then the agent could no longer reload or roll back | The check now refuses a change that would remove the access the agent itself needs |
| Everything passed on my Mac. The first run on a Linux CI runner failed because the container's user couldn't read the secrets folder; Docker Desktop hides file ownership | Run the end-to-end test on Linux early |
| A plan that needed no cloud credentials passed on my machine only because my machine had them | Test in a container that has none |
| Terraform starts every provider in a configuration, selected or not, and Azure's refuses to start without credentials | Give Azure its own root |

## How far it's tested

The Docker path is tested end to end on a Mac and, since I fixed what the Mac had hidden, on a Linux CI runner too. That turned up three problems, two of them real bugs in the platform. The first release predates those fixes.

ECS was applied once to a real AWS account and torn down, before I moved the controller to the stock image: it came up, served Jenkins, applied a good change, rejected a bad one and rolled back one that failed at apply time. The current shape hasn't been applied there. The other targets, Kubernetes included, pass validation and unit tests against mocked providers, but I haven't applied them to a real account or cluster, so treat them as unproven. I've run the template end to end on a Mac and on a Linux machine, and on the Linux one from the published repositories and the real release, then torn it down.

My own controller isn't on this yet. That's the next step, and I'll write it up once it's done.

## What applies to you

- One host and a Jenkins you tend by hand: the Docker setup and the agent.
- Already deploying with Terraform: the module layout and the rule about secrets.
- Secrets already in a cloud: the secret-manager pieces work on their own.
- Config as code, but changes applied by hand: the check, reload, rollback loop, whatever runs it.

## Where to look

The README is the tour. The docs folder explains the reasoning and has a status page that says what has and hasn't been proven. Both are in [the repo](https://github.com/clusterzer0/jenkins-platform).

AI tools helped draft this post.
