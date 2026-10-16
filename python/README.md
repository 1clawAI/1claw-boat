# boat-oneclaw (Python)

Give every [boat.dev](https://boat.dev) sandbox its own [1Claw](https://1claw.co) identity, and no model keys.

```python
from boat_oneclaw import OneClaw

oc = OneClaw.from_env()
with oc.sandbox() as sbx:
    print(sbx.run("python3 -c 'import oneclaw_sandbox as oc; print(oc.chat(\"hi\"))'").stdout)
# on exit: the sandbox is stopped and its 1Claw agent deleted (its token is revoked)
```

See the [repository README](../README.md) for the full story, setup and examples.
