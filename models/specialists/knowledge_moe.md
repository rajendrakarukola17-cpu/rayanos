# knowledge_moe

**Kind:** Execution specialist
**Status:** `execution`

| field | value |
|---|---|
| model file | `models/knowledge-moe-32b-q4.gguf` |
| quantisation | Q4_K_M |
| approx. size | 20.0 GB |
| min RAM to load | 24.0 GB |
| context | 8192 |
| keep_alive | 0 |
| task shapes | broad_knowledge |
| conflicts with | coder, math, csv, citation_rag |

## Notes

32 GB tier only; on smaller tiers min_ram_gb excludes it by design

## Activation

Place the GGUF at the path above. No code change is needed:
`dispatch` checks file presence at request time.

```
./populate_models.sh
```

Absent the file, dispatch returns a reasoned fallback to the Main
Brain rather than raising.
