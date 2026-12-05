# Tracing guide

## One row per edge

| Caller | Called symbol | Input shape | Output shape | Evidence | Status |
| --- | --- | --- | --- | --- | --- |
| `api/upload.py: post()` | `validate_upload()` | multipart file, user id | `Upload` or `ValidationError` | `api/upload.py` line 41 | verified |
| `validate_upload()` | virus scan worker | queue message | none (async) | queue name in `settings` | inferred |

A dependency list is not a data-flow map. The table should let a reader follow one input end to end.

## Where to look first

- Entry points: route tables, CLI definitions, job schedulers, message consumers, `main` functions.
- Registration: dependency injection containers, plugin registries, decorators, URL configuration. Dynamic dispatch hides here.
- Boundaries: serialization and parsing, authentication and authorization, database access, outbound HTTP, caches, queues.
- Pins: tests, schema files, migrations, typed interfaces, API descriptions.

## Several entry points

List them all, then pick the one the question is about. Note which others share the code under change, because those are the callers a change can break without a test noticing.

## Hidden boundaries

Look for places where the same value changes meaning: a string that becomes a parsed date, an id that becomes a tenant-scoped id, a default filled in by a framework. Record both sides of the conversion.

## When evidence runs out

If a service, credential or generated file is unavailable, stop at the last verified edge. Name what is missing and what it would confirm. Do not draw the connection anyway.
