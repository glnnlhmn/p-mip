<!-- Path: docs/history.md -->
# Project History: How `p-mip` Came to Be

Every small tool has a backstory. This one is mostly about learning when to stop building and ship something simple.

## 1. The Spark

While working on a genealogy tool, I decided to learn and use GitHub Projects properly. Even as a solo developer, I wanted to practice running my own sprints, using CI, and keeping things organized. GitLab was an option, too, but it was far more than I needed for a straightforward demonstration of my own workflow.

Because I use AI to help me work through projects, I found myself constantly asking for bash commands to pull projects, open issues, and issue details. That meant a lot of `gh` syntax—and while the LLM usually gave me good commands, the output varied enough from run to run that it kept tripping up my workflow. After a few tries adjusting the prompts, I decided the simpler answer was to figure it out once, wrap it in a small command that always returned the same shape of output, and teach the AI to use that instead.

(Don't panic—yes, I could have memorized every `gh` flag and JSON option in bash. Writing a tiny wrapper once was just a lot more fun and repeatable.)

## 2. From `gh-project-ops` to `p-mip`

This tool originally started under a different name: **`gh-project-ops`**. That was a mouthful, and the original idea was way too big—it was supposed to set up entire projects, configure repos, add items, and basically reinvent a whole management suite.

Reality struck pretty quickly. I realized I could set up a repo and project board fairly quickly without building a giant tool for it. (I also have a separate project—where `crisp.toml` comes from—that keeps my repos consistent with hooks and actions, though that's a story for another day.)

So I scaled it back to a strictly **read-only** utility for pulling project data I could paste straight into an AI prompt to see how things were going. It became **`p-mip`** (*Project Management Intelligent Prompts*) because the shorter name `mip` was already taken by a much bigger library.

## 3. Why It's Built This Way

Once the scope shrank, every other decision got easier:

- **Zero Python runtime dependencies:** Keeping `dependencies = []` in `pyproject.toml` makes the tool easy to install, easy to test, and easy to trust. The only external dependency is the GitHub CLI (`gh`).
- **Raw JSON over fancy output:** I started thinking about formatted tables and tons of display options, then remembered I mostly just needed reliable JSON to feed into a prompt. (`output.py` actually supports pretty-printed JSON already—I just left the CLI flag out for now, which makes a nice small contribution if someone ever wants to add it.)
- **AI-assisted, test-first:** AI wrote most of the implementation lines, and I set up the controls, quality gates, and tests to verify everything. I like `pytest`, so this was also a fun chance to practice writing tests *before* the code—even if a few edge cases popped up along the way. By the time `1.0.0` ("First Light") wrapped up, the suite had grown past **230 tests**.

## 4. A Distraction That Paid Off (and Why It's Open to Beginners)

`p-mip` wasn't my main project. It wasn't even the helper project I built to support my main project—it was a small "distraction" project to help with both of them. Realizing that and cutting the scope down did three things:

1. Let me get back to what I was actually working on.
2. Gave me a small, dependable tool that saves a lot of time on my other projects.
3. Left the door open for someone else to contribute *just a little*.

Honestly, this tool was built for me, and it'll probably mostly be used by me. But I have friends in the Boston Python user group who spend a lot of time giving back, and opening up a small, approachable repo for first-time contributors felt like the least I could do. I'd genuinely rather see a few different people drop in and make a small PR than see someone try to turn this into something huge.

**RIP scope creep.**
