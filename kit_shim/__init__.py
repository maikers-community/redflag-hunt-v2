"""Stand-in for the organiser's starter kit.

The kit (practice story, JSON schema, search wrapper, caching fetch helper, scorer and
matcher) had not been published when the project started. This package implements the
same five interfaces from the published rules so that the system can be built and
measured. Every guess it encodes has an ID in ``docs/ASSUMPTIONS.md``.

Once the kit is in ``vendor/kit/``, adapters delegate to it and this package remains as
a test double only (brief, section 3, "Kit intake").
"""
