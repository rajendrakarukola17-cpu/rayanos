# citation_rag

**Kind:** Execution specialist
**Status:** `execution`

| field | value |
|---|---|
| model file | `models/granite-4.2-8b-q4.gguf` |
| quantisation | Q4_K_M |
| approx. size | 5.0 GB |
| min RAM to load | 9.0 GB |
| context | 8192 |
| keep_alive | 0 |
| task shapes | research |
| conflicts with | debugger, html_clean, knowledge_moe |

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
