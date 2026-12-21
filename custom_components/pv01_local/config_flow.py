"""Private, local setup; no panel settings shipped."""
import voluptuous as vol
from homeassistant import config_entries
from .setup_data import parse_setup

class PV01ConfigFlow(config_entries.ConfigFlow, domain="pv01_local"):
    VERSION=1
    async def async_step_user(self,user_input=None):
        await self.async_set_unique_id("pv01_local")
        self._abort_if_unique_id_configured()
        errors={}
        if user_input is not None:
            try:cfg=parse_setup(user_input)
            except (ValueError,TypeError,KeyError,AttributeError):errors['base']='invalid_config'
            else:return self.async_create_entry(title="PV-01 Open-Meteo",data=cfg)
        return self.async_show_form(step_id="user",errors=errors,data_schema=vol.Schema({
            vol.Required("approve_ha_location",default=False):bool,
            vol.Required("groups_json"):str,
            vol.Required("counter_entities"):str,
            vol.Required("archive_filename"):str,
            vol.Required("model",default="dwd_icon_eu"):str,
        }))
