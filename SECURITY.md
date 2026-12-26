# Security

## Reporting a problem

Please **don't open a public issue** for a security problem. On this repository's page choose **Security → Report a vulnerability**: only the maintainer sees
it. Say what you did, what happened and which version you run (More → Software Update). This is a hobby project, so please allow some time for an answer.

Only the latest version gets fixes.

## What the app protects against, and what it doesn't

It is made for a home network, not for the open internet.

| | |
|---|---|
| Strangers on your network | Anyone who can open the app can use it, unless you set `APP_PASSWORD`. The login is HTTP Basic: use it with HTTPS (a reverse proxy) wherever others could listen in. |
| Other websites in your browser | Their requests are refused (`Origin` and `Sec-Fetch-Site` are checked), and so are names the app doesn't know (`ALLOWED_HOSTS`), which stops DNS rebinding. |
| Code injected into the page | Everything from the receiver, the network and GitHub is shown as text, and the page's Content Security Policy only lets its own scripts run, each by its fingerprint. |
| A second command hidden in a value | One printable line for each command, 120 characters at most. |
| The app as a stepping stone | It only connects to private addresses, and only searches private networks, when asked. An address in `AVR_IP` is up to you. |
| A device that pretends to be a receiver | Its answers have size limits, XML can't use entities, and it can't send the app to another address. |
| The check for updates | Your server reads two public files of this repository, at one fixed address, once a day (**More → Software Update** turns it off). Nothing about your home is sent. The answer is only shown as text: the app never downloads or installs anything itself. |
| Flooding | 25 commands a second from one page or address, less for searches; 10 wrong passwords lock an address out for 5 minutes. |
| A break-in | The container runs as an ordinary user without any privileges, on a disk it can't write to except for its settings. |

`settings.json` holds your receiver's address, and no secrets. A log at the `DEBUG` level shows every command.

The app serves plain HTTP. If you put it behind HTTPS, set `Strict-Transport-Security` there.
