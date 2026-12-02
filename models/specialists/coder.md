# coder

**Kind:** Execution specialist
**Status:** `execution`

| field | value |
|---|---|
| model file | `models/qwen3.5-coder-7b-q4.gguf` |
| quantisation | Q4_K_M |
| approx. size | 4.4 GB |
| min RAM to load | 8.0 GB |
| context | 8192 |
| keep_alive | 0 |
| task shapes | coding, debug |
| conflicts with | math, sql, csv, knowledge_moe |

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
