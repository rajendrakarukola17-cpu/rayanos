# diagram

**Kind:** Execution specialist
**Status:** `execution`

| field | value |
|---|---|
| model file | `models/qwen2.5-coder-3b-q4.gguf` |
| quantisation | Q4_K_M |
| approx. size | 2.0 GB |
| min RAM to load | 5.0 GB |
| context | 8192 |
| keep_alive | 0 |
| task shapes | diagram |
| conflicts with | csv, vision |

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
