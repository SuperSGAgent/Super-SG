# M02 Capability Matrix

| Capability | OpenAI | Grok | OpenAI-compatible | Local compatible | Enforcement |
|---|---:|---:|---:|---:|---|
| Text generation | declared | declared | declared | declared | adapter contract |
| JSON object | declared/tested per profile | declared/tested per profile | declared/tested per profile | declared/tested per profile | adapter chooses response format |
| JSON schema strict | profile-specific | profile-specific | provider-specific | provider-specific | never assumed |
| Tool calling | profile-specific | profile-specific | provider-specific | provider-specific | capability does not grant policy permission |
| Streaming | profile-specific | profile-specific | provider-specific | provider-specific | not used by M02 routes |
| Vision | model-specific | model-specific | provider-specific | provider-specific | existing media role remains separate |
| Context window | explicit profile value | explicit profile value | explicit profile value | explicit profile value | budget validation |
| Usage fields | normalized when returned | normalized when returned | optional | optional | nullable normalized usage |

## Existing-solution preflight

LiteLLM is not installed in the current API environment. The three live conversation routes already target a small OpenAI-compatible surface. Adding the full LiteLLM dependency/proxy in M02 would duplicate the existing Admin surface and expand the operational/security footprint without proving a needed protocol. M02 therefore places a narrow internal interface over a bounded OpenAI-compatible adapter. A future provider that cannot satisfy this contract can add an official adapter behind the same interface; LiteLLM may be reevaluated when there are multiple genuinely different provider protocols.

## Parameter isolation

Business routes specify only role, messages, response schema, temperature and output budget. `response_format`, URL path, auth header, token usage parsing and provider request IDs belong to the adapter. Provider-only options are not accepted by public chat requests.
