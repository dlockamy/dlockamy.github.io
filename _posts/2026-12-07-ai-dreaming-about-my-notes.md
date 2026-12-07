---
layout: post
title: "I asked an AI to dream about my notes"
date: 2026-12-07
categories: [ai, experiments]
tags: [local-ai, obsidian, image-generation, knowledge-management, experiments, ai-assisted-development]
excerpt: "I built a loop that turns noise into pictures, names what it sees, and matches the result against my 1,400 notes. The pictures were lovely and found no real links. The boring text comparison did."
image: /images/ai-dreaming-about-my-notes.png
syndicate: true
social:
  linkedin: |-
    I had a local AI "dream" about my 1,400-note vault: start from noise, name what it sees, paint it back, repeat, then match every dreamed thing against the notes to find links I'd missed.

    Blind-reviewed, the dream-suggested links were 0 for 27. Plain text similarity between notes was about 45 to 50% genuine. The pictures were better as a creative prompt than as a search tool.

    Short post on what I tried, what failed, and what I'd keep.

    #LocalAI #Obsidian #KnowledgeManagement
  bluesky: |-
    I had a local AI dream about my 1,400-note vault, then matched the dreams to notes to find missing links. Blind-reviewed: 0 of 27 dream links were real. Plain text similarity: about half. The dreams were better as an idea prompt than a search tool.
  mastodon: |-
    I had a local AI dream about my 1,400-note vault, then matched the dreams to notes to find missing links. Blind-reviewed: 0 of 27 dream links were real; plain text similarity gave about half. The dreams worked better as an idea prompt than a search tool. #LocalAI #Obsidian
author: Douglas Lockamy
ai_assisted: true
---

I keep my notes in one big folder of Markdown, about 1,400 files. Somewhere in there are connections I haven't made: two notes about the same problem, a decision that quietly replaced an older one. So I tried something silly to find them. I let an AI dream.

## The loop

1. Start with random noise.
2. Show it to a local vision model with no prompt and let it say what it sees. Noise looks like clouds, so it sees clouds, cells, now and then a dragon.
3. Paint what it saw back into the image with a local image model on a spare GPU box, so the next look sees something new.
4. Repeat for about 24 steps, so the pictures drift from one thing to the next.
5. Match every dreamed thing against all my notes, by meaning and by image, and list pairs of notes it evoked together that I'd never linked.

One of the dreams went flower, butterfly, dragon, phoenix, gemstone, fox. It's a nice walk, and it's the image at the top of this post.

## What the dreams did

They were not random. Two notes that a dream evoked together were already linked about twice as often as chance. Across six dreams, about fifteen notes kept coming back, mostly the ones that describe how something looks. And the loop has taste: left alone it drifts toward cathedrals, maps and microscope slides. Two of my dreams ended at Notre-Dame.

The part that mattered was what I did with the unlinked pairs. I had separate AI reviewers, none told how a pair was chosen, read the notes behind each one and say whether the connection was real. I mixed in pairs I knew were linked and pairs picked at random, so I could tell whether the reviewers were any good.

The result: **0 of 27 dream-suggested links were genuine.** The raw candidates were full of traps: folder siblings, like two chapters of the same document, and shared words, like a dreamed building's "architecture" matching an architecture review. The dreams' unlinked pairs were not even as related as random ones.

## What worked instead

Skipping the pictures and comparing the notes' text directly gave about 45 to 50% genuine pairs over three blinded rounds (14 of 30 for the best whole-vault matches). The good ones were "what happened next" links: a later review that overturns an earlier "leave it alone," or an outcome note that proves an older plan's remaining steps. Neither note pointed at the other.

The same idea turned into a staleness check: 7 real findings in 30 candidates, each backed by a quote I could check, like a handoff saying nothing had been published while its follow-up reported it had been.

I also tried copying ideas from sleep research, such as seeding each night's search from recent notes. No variant beat the plain ranking. One round scored 6 of 10 and I nearly built around it. The repeat scored 3 of 10.

## Where the dreams did help

Given a short brief and a list of what a project already has, a "forced decision" version of the loop, where the model must name what each part of the image is, produced 43 on-theme ideas in 18 minutes for a side project. They were narrow, though: asked for machines, it gave me machines, a third of them near-duplicates.

So I'd call it a prompt for brainstorming, not a way to find facts. Research on AI image tools suggests they can anchor people to what they've seen, so my rule is to write my own ideas first and read the dream's second.

## Caveats

This is one vault and small numbers. The reviewers were AI, with controls but not a human check on every verdict. I haven't tested whether dream images beat a plain text prompt for brainstorming. That's the next experiment.

If you try something like this, three things carry over: measure against random pairs, use blinded reviewers with controls, and repeat any good result on a second day before you believe it.
