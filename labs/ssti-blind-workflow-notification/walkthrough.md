# Walkthrough: Approval notifications (SSTI-04)

**Engine:** Jinja2 3.1.6 on Python 3.12 (worker `render-notify`) · **Account:** `priya.raman`

## 1. Find the feature

Sign in as `priya.raman` and open **Workflows → Purchase request approval → Notifications → 1**. The
notification body uses merge fields and conditions, for example:

```
Hello {{ approver.full_name }},

{{ request.requester }} submitted {{ request.number }} for {{ request.currency }} {{ request.amount }} ({{ request.vendor }}).
{% if request.amount > 10000 %}This request is above 10,000 and needs your approval today.
{% endif %}
{{ tenant.name }} - {{ tenant.support_email }}
```

**Send test** answers *"Test notification sent to 2 recipients"*. The rendered e-mail is never shown.

## 2. Build a boolean oracle

A message that renders to nothing is not sent. Replace the body with a condition that is true:

```
{% if 7*7 == 49 %}x{% endif %}
```

→ *sent*. Now a false one:

```
{% if 7*7 == 50 %}x{% endif %}
```

→ *skipped: the rendered message is empty*. The server evaluates your expressions, and the status
tells you whether a condition was true.

## 3. Find the secret

The documented fields include `tenant.name` and `tenant.support_email`. The same tenant settings object
holds the outbound mail relay configuration, `tenant.mail_relay`, with a `password`.

## 4. Extract it character by character

Ask about one position at a time. The password is 8 characters from `a–z` and `0–9`:

```
{% if tenant.mail_relay.password[0] == 'a' %}x{% endif %}
```

*sent* means the first character is `a`; *skipped* means it is not. With an intruder tool, mark the
index and the character as payload positions (cluster bomb: index 0–7, characters a–z0–9) and filter the
responses for "sent". At most 8 × 36 = 288 requests recover the password.

## 5. Submit it

Enter the 8 characters in **Check your solution** on the lab page. The validator compares them with the
password it generated at the last reset.

## 6. The fix

Switch to the patched build and repeat step 4: every guess now gives the same answer, because the secure
build renders in `ImmutableSandboxedEnvironment` with plain dictionaries and the tenant entry has no
relay settings at all. Legitimate conditions such as `{% if request.amount > 10000 %}` still work.
