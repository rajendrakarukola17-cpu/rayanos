# debugger

**Kind:** Execution specialist
**Status:** `execution`

| field | value |
|---|---|
| model file | `models/phi-4-mini-3.8b-q4.gguf` |
| quantisation | Q4_K_M |
| approx. size | 2.5 GB |
| min RAM to load | 6.0 GB |
| context | 8192 |
| keep_alive | 0 |
| task shapes | debug |
| conflicts with | math, citation_rag |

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
