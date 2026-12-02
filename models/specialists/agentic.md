# agentic

**Kind:** Execution specialist
**Status:** `execution`

| field | value |
|---|---|
| model file | `models/graft-1b-agentic-q6.gguf` |
| quantisation | Q6_K |
| approx. size | 0.97 GB |
| min RAM to load | 3.0 GB |
| context | 8192 |
| keep_alive | 0 |
| task shapes | agentic |
| conflicts with | (none) |

## Notes

—

## Activation

Place the GGUF at the path above. No code change is needed:
`dispatch` checks file presence at request time.

```
./populate_models.sh
```

Absent the file, dispatch returns a reasoned fallback to the Main
Brain rather than raising.
