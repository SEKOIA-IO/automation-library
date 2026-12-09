## Configuration

### Retrieve the SIEM API key of the domain

1. Log in to the e-securemail administration console (`https://www.security-mail.net` by default).
2. Select the protected domain to collect.
3. In the **Tracking** menu, open **SIEM integration**.
4. In the **Endpoint & authentication** section, copy the **Domain API key**.

The key belongs to one domain: create one account per protected domain, each with the key of its domain. The key is generated on the first visit of the page and stays the same afterwards. A disabled domain no longer answers, whatever its key.

### Account settings

- `api_host`: URL of the console you log into, as shown in the **Endpoint** of the **SIEM integration** page without the `/siem/suivi` path. Keep the default `https://www.security-mail.net` unless your console has another address. Only `https://` URLs are accepted, since the key is sent with every request.
- `api_key`: the Domain API key retrieved above.

The account validation asks the API for a one-second period: a wrong key or a disabled domain is reported when the account is saved.

### Collection delay

The API serves an event about two minutes after the message was filtered, the time the filtering results need to reach its database. The connector then forwards it within one collection cycle (`frequency`, 60 seconds by default). On its first start, the connector collects the last five minutes. After an interruption, it catches up on the missed period one hour at a time, up to seven days back.

### Troubleshooting

An authentication failure shows in the connector logs as `Failed to forward events`, with the reason `Authentication failed: the SIEM API key is missing, invalid or the domain is disabled`. Check the key on the **SIEM integration** page of the domain, then update the account.
