# ocr

**Kind:** Execution specialist
**Status:** `execution`

| field | value |
|---|---|
| model file | `models/paddleocr-vl-0.9b-q4.gguf` |
| quantisation | Q4_K_M |
| approx. size | 1.0 GB |
| min RAM to load | 4.0 GB |
| context | 8192 |
| keep_alive | 0 |
| task shapes | ocr |
| conflicts with | extract, vision |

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
