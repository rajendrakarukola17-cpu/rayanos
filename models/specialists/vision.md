# vision

**Kind:** Execution specialist
**Status:** `execution`

| field | value |
|---|---|
| model file | `models/qwen3.5-2b-vision-q4.gguf` |
| quantisation | Q4_K_M |
| approx. size | 1.9 GB |
| min RAM to load | 5.0 GB |
| context | 8192 |
| keep_alive | 0 |
| task shapes | vision |
| conflicts with | diagram, ocr, gui |

## Notes

needs the mmproj companion file; see models/specialists/vision.md

## Activation

Place the GGUF at the path above. No code change is needed:
`dispatch` checks file presence at request time.

```
./populate_models.sh
```

Absent the file, dispatch returns a reasoned fallback to the Main
Brain rather than raising.
