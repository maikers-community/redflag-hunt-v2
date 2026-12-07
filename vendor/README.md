# vendor

`vendor/kit/` is where the organiser's starter kit goes, exactly as received: practice
story, JSON schema, search wrapper, caching fetch helper, baseline, scorer and matcher.

For Johannes, when the kit arrives:

1. Unpack it into `vendor/kit/` without changing anything.
2. Start the next Claude Code session and say that the kit is there. The session begins
   with the `kit-intake` skill and nothing else (brief, section 3).

Files under `vendor/kit/` are never edited (invariant I4). Kit intake records the
SHA-256 of every file in `vendor/kit.manifest.json`, and `make check` fails from then on
if a kit file changes.
