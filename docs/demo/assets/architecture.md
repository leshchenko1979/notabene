# Sync service — architecture

The sync service keeps a document cache per tenant and replays queued
mutations when a client reconnects.

## API

`POST /v1/sync` accepts a mutation batch and returns the committed cursor.
Clients retry with exponential backoff; a rejected batch returns the
last known cursor and the client re-reads before sending again.

## Requests

| Endpoint | Method | Limit |
| --- | --- | --- |
| `/v1/sync` | POST | 200 batches/min |
| `/v1/sync/{cursor}` | GET | 600 req/min |
| `/v1/blob` | PUT | 20 MB per object |

The sync endpoint returns 429 above 200 batches per minute and the client
honours `Retry-After`.

## Error rate

| Service | Error rate | p99 |
| --- | --- | --- |
| sync | 42% | 180 ms |
| blob | 0.4% | 210 ms |

A failed batch leaves the cursor uncommitted and is retried by the client.
