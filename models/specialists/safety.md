# safety

**Kind:** Execution specialist
**Status:** `execution`

| field | value |
|---|---|
| model file | `models/llama-guard-3-1b-q4.gguf` |
| quantisation | Q4_K_M |
| approx. size | 0.955 GB |
| min RAM to load | 3.0 GB |
| context | 8192 |
| keep_alive | -1 |
| task shapes | safety |
| conflicts with | (none) |

## Notes

keep_alive=-1: a guard that has to cold-load is a guard that is skipped

## Activation

Place the GGUF at the path above. No code change is needed:
`dispatch` checks file presence at request time.

```
./populate_models.sh
```

Absent the file, dispatch returns a reasoned fallback to the Main
Brain rather than raising.
