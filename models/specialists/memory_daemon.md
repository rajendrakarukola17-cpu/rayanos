# memory_daemon

**Kind:** Execution specialist
**Status:** `execution`

| field | value |
|---|---|
| model file | `(none — see Notes)` |
| quantisation | inherits |
| approx. size | 0.0 GB |
| min RAM to load | 0.0 GB |
| context | 8192 |
| keep_alive | -1 |
| task shapes | memory |
| conflicts with | (none) |

## Notes

no model of its own: runs on the Main Brain slot, so dispatch routes to L4

## Activation

Place the GGUF at the path above. No code change is needed:
`dispatch` checks file presence at request time.

```
./populate_models.sh
```

Absent the file, dispatch returns a reasoned fallback to the Main
Brain rather than raising.
