# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class WMSCarrier(Document):
	def validate(self):
		self.scac = (self.scac or "").strip().upper() or None
		url = (self.tracking_url or "").strip()
		if url and "{0}" not in url and "{tracking_no}" not in url:
			frappe.throw(
				_("Put {0} in the tracking URL where the tracking number goes.").format("{tracking_no}")
			)
		self.tracking_url = url or None

	def tracking_link(self, tracking_no: str | None) -> str | None:
		return tracking_link(self.tracking_url, tracking_no)


def tracking_link(url: str | None, tracking_no: str | None) -> str | None:
	if not url or not tracking_no:
		return None
	return url.replace("{tracking_no}", tracking_no).replace("{0}", tracking_no)
