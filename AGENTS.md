# Notes for AI agents

These are the notes for AI agents working on the Python version of the Mojolicious web framework. They cover what an
agent cannot learn from reading the code alone, and what agents have gotten wrong here in the past. The rules for all
contributions are in the [contributing guide](docs/Contributing.md), including the commands for all checks our CI runs,
and they apply to you as well.

## Responsibility

AI-assisted contributions are welcome. A human submits every contribution and takes full responsibility for it.

- Do not open issues or pull requests yourself, and do not push to a repository of the project.
- Do not list yourself as author or co-author of a commit. Leave out the `Co-Authored-By` line, even if you add one by
  default.
- Help your human understand the change well enough to explain and defend it in review.
- Tell your human what you did not test or are not sure about, so they can verify it before they submit.
- Security issues are never reported in public. Follow the [security policy](SECURITY.md) instead.

## Design

We are conservative about new features, and most of the work is in keeping what exists simple.

- A change has to fit the API as if it had always been there. If it needs a special case, a hardcoded list or a
  workaround in an unrelated place, it is not the right fix yet.
- When behaviour is in doubt, follow the RFC or the WHATWG standard, and name the section in your summary.
- Before you design something new, look at how [Mojolicious](https://github.com/mojolicious/mojo) and
  [mojo.js](https://github.com/mojolicious/mojo.js) solve the same problem. Port the behaviour, but write it like
  Python.
- No new dependencies. The ones we have need to be replaceable, so keep each one behind the module that already uses it,
  and turn its exceptions into `HTTPError`, `UserAgentError` or builtins like `ValueError`.
- Make the smallest change that solves the problem. No refactoring on the side, and no changes without a clear benefit.

## Code

Everything should look like it was written by a single person. Read the code around your change first, and then write
yours the same way.

- Short functions, and short comments that are correctly capitalized. Comments explain why, the code shows what.
- Prefer a few plain statements over one dense expression that has to be decoded.
- Everything that handles untrusted input needs to stay fast for large and hostile input. Watch out for regular
  expressions that backtrack, loops that rescan the same data, and recursion that depends on the input.
- A claim about performance needs a measurement. Benchmark before and after, and include the numbers.
- Never edit `mojo.css` and `mojo.js` in `src/mojolicious/resources` by hand, they are built from the `assets`
  directory.

## Tests

It is not a feature without a test, and a bug fix needs a test that fails without it.

- Add tests to the existing file for the module.
- Test our own code through its public API, and do not import dependencies. The `monkeypatch` fixture is for environment
  variables and the working directory, not for replacing our own code.
- No assertions on timing. Test for the result, not for how fast it arrived.
- Keep tests fast and small, with the least input that shows the problem.

## Documentation and Changelog

- Keep the wording of neighbouring entries, and prefer an example over a paragraph.
- Do not add warnings for rare or theoretical problems.
- Every change a user can notice gets one entry for the unreleased version in `CHANGELOG.md`, in the style of the
  entries around it. Changes that can break applications belong under "Incompatible Changes".
- An entry is only called a "security issue" if the problem can reasonably be exploited. Everything else is a bug.

## Pull requests

Squash your commits before review, one commit per feature or fix.
