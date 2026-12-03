# Walkthrough: Quote API (REST-01)

```bash
curl -s http://127.0.0.1:8580/api/v2/quotes/preview -H "X-API-Key: <your key from /account>" \
  -H "Content-Type: application/json" \
  -d '{"customer":"KRD-10053","lines":[{"sku":"KR-1001","quantity":50}],"notes":[{"audience":"customer","text":"{{7*7}}"}]}'
```
