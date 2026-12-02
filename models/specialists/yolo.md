# yolo

**Kind:** Execution specialist
**Status:** `execution`

| field | value |
|---|---|
| model file | `models/yolov11-nano.onnx` |
| quantisation | FP16 |
| approx. size | 0.006 GB |
| min RAM to load | 2.0 GB |
| context | 8192 |
| keep_alive | 0 |
| task shapes | detection |
| conflicts with | (none) |

## Notes

ONNX runtime, not llama-server; dispatch only reports it is present

## Activation

Place the GGUF at the path above. No code change is needed:
`dispatch` checks file presence at request time.

```
./populate_models.sh
```

Absent the file, dispatch returns a reasoned fallback to the Main
Brain rather than raising.
