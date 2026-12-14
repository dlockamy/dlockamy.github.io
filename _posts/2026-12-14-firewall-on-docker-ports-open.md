---
layout: post
title: "A firewall that's on can still leave your Docker ports open"
date: 2026-12-14
categories: [infrastructure, benixos]
tags: [firewall, ufw, docker, iptables, homelab, security, ai-assisted-development]
excerpt: "I turned on a firewall on a remote server that runs Docker, with a timer that undoes it unless I confirm. Eight of eight probes from another machine came out right. The catch is that ufw alone would not have closed the Docker ports."
image: /images/firewall-on-docker-ports-open.png
syndicate: true
social:
  linkedin: |-
    I turned on a firewall on a remote server that runs my lab's Docker services, then probed it from another machine. 8 of 8 checks came out right: the ports I wanted open were open, and the registry port and a random port were closed.

    The catch: a plain ufw rule wouldn't have closed any of the Docker ports. Docker's published ports are rewritten and forwarded to the container, so they never meet ufw's inbound rules. A firewall that looks enabled can still leave them open. The rules have to go in Docker's own filter chain, with everything else dropped by default.

    The other risk was locking myself out of a box I can only reach over SSH. The script allows my SSH range before it enables the firewall, refuses to run if my own connection is outside that range, and arms a 120-second timer that switches the firewall off and restores the old config unless I confirm.

    If you run Docker behind ufw, test from another machine, not from the host. Do you?

    Drafted with AI assistance.
  bluesky: |-
    Turned on ufw on a remote Docker host, then probed it from another machine: 8 of 8 checks right. The catch: ufw rules alone don't touch Docker's published ports, which are forwarded, not inbound. Filter them in DOCKER-USER, and arm a rollback timer first.
  mastodon: |-
    I turned on ufw on a remote server that runs Docker, with a 120-second rollback timer, then probed it from another machine: 8 of 8 checks came out right. The catch is that ufw alone doesn't close Docker's published ports, because they are forwarded and never meet its inbound rules. They need filtering in the DOCKER-USER chain. #Docker #ufw #homelab
author: Douglas Lockamy
ai_assisted: true
---

I put a firewall on the server that runs my lab's registry in Docker. I manage that server over SSH, so there were two ways to get it wrong: leave ports open that I thought were closed, or lock myself out.

## Why ufw alone isn't enough

`ufw allow` and `ufw deny` control inbound traffic. A port that Docker publishes isn't inbound traffic. Docker rewrites the destination and forwards the packet to the container, so it never meets ufw's inbound rules. A firewall can show as enabled while a published port stays reachable.

Docker leaves one chain alone for exactly this, `DOCKER-USER`, and checks it before its own accept rules. So that's where the rules go: allow the two published ports I want from my LAN, and drop every other forwarded connection. A port someone publishes by mistake later starts out closed.

## Not locking myself out

The apply script does four things before it turns anything on:

- It refuses to run unless my own SSH connection comes from inside the allowed range.
- It backs up the current config.
- It adds the SSH allow rule first, then enables the firewall.
- It arms a 120-second timer that switches the firewall off and restores the backup. Nothing cancels the timer except a separate confirm command, which I run only after everything checks out.

Forty-seven tests run against stubbed commands, so none of this needed root to try.

## What I got wrong first

My first plan made three claims that were wrong, including that ufw's inbound rules would cover the tunnel port. A review of the plan before I applied it caught them. The version that ran is the one in the sections above.

## The result

I applied it on 12 December and ran eight probes from a different machine, covering the ports I meant to expose, the registry port that must stay private, and a random port. All eight behaved as intended. The services kept running, and I confirmed within the timer window.

## Limits

This is one host. The two open ports are open to my whole LAN, so what actually protects them is the certificate check behind them. I haven't yet checked that the setup comes back the same after a reboot. If you copy the idea, probe from outside the machine, and arm the timer before you enable anything.

AI tools helped draft this post.
