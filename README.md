<img src="custom_components/yealink_xml/brand/icon.png" alt="" width="64" height="64" align="right">

# Yealink XML Browser

Turns a Yealink desk phone into a Home Assistant remote: a menu on its screen for lights, switches, locks, scenes and scripts, plus notifications pushed to the phone.

[![Add to Home Assistant Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=vibribbonee&repository=yealink-xml&category=integration)

<img src="docs/phone.jpg" alt="The Home menu on the phone's screen" width="640">

## What you get

- **A menu per phone**, with the entities you pick, in your order, behind its own login. Wrong logins count as failed Home Assistant logins, so `ip_ban_enabled` bans them too.
- **Notifications** on the phone's screen, with an optional beep or ringtone.

Tested with the Yealink T42U.

## Setup

1. Install with the button above and restart Home Assistant.
2. **Settings → Devices & services → Add integration → Yealink XML Browser.** Pick the entities.
3. Follow the notification it shows to point the phone's XML Browser at Home Assistant.

In the phone's web interface, under **Features → Remote Control**:

- **Action URI Allow IP List:** add Home Assistant's address (for the buttons).
- **Push XML Server IP Address:** Home Assistant's address (for notifications).

Do Not Disturb buttons also need `features.dnd.allow=1`.

The menu login is stored hashed; if you forget it, set a new one under **Configure**. Plain HTTP sends the phone's login unencrypted, so use a trusted network or HTTPS.

## License

[MIT](LICENSE)
