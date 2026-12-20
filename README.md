<img src="custom_components/yealink_xml/brand/icon.png" alt="" width="64" height="64" align="right">

# Yealink XML Browser

Use a compatible Yealink desk phone as a physical remote for Home Assistant.

[![Add to Home Assistant Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=vibribbonee&repository=yealink-xml&category=integration)

## Features

- **Control Home Assistant from the phone.** Open an XML menu to control lights and switches or run scenes and scripts.
- **Choose what each phone sees.** Select and order its menu entries and protect the menu with its own login. Wrong passwords show up as failed logins in Home Assistant, and are banned along with other failed logins if you use `ip_ban_enabled`.
- **Send phone notifications.** Push a message to the screen with an optional beep or ringtone.

Tested with the Yealink T42U.

## Install

Install from Home Assistant Marketplace and restart Home Assistant. Then go to **Settings → Devices & services → Add integration → Yealink XML Browser**. Choose the entities to expose, then use the setup notification to configure the phone’s XML Browser.

[Phone notification action](custom_components/yealink_xml/services.yaml)

## Phone settings

On the phone's web interface:
- **Features → Remote Control → Action URI Allow IP List:** add Home Assistant's address, for the phone buttons.
- **Features → Remote Control → Push XML Server IP Address:** Home Assistant's address, for notifications.
- **Do Not Disturb buttons:** need `features.dnd.allow=1`.

The menu login is stored as a salted hash, so Home Assistant can't show it again; set a new one in the options if you lose it. Over plain HTTP, the phone's web login travels unencrypted: use a trusted network or HTTPS.

## Contributing

Pull requests are welcome. Describe the change and how you tested it.

[MIT license](LICENSE). OpenAI Codex assisted with development, testing, and documentation.
