# translate

**Kind:** Execution specialist
**Status:** `execution`

| field | value |
|---|---|
| model file | `models/hy-mt3-1.8b-q5_k_m.gguf` |
| quantisation | Q5_K_M |
| approx. size | 1.4 GB |
| min RAM to load | 4.0 GB |
| context | 8192 |
| keep_alive | 0 |
| task shapes | translate |
| conflicts with | html_clean |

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
