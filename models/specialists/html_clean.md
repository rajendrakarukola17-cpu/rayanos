# html_clean

**Kind:** Execution specialist
**Status:** `execution`

| field | value |
|---|---|
| model file | `models/readerlm-v2-1.5b-q5.gguf` |
| quantisation | Q5_K_M |
| approx. size | 1.2 GB |
| min RAM to load | 4.0 GB |
| context | 8192 |
| keep_alive | 0 |
| task shapes | html_cleanup |
| conflicts with | extract, citation_rag, translate |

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
