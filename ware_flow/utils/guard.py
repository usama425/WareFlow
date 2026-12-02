"""Documents WareFlow keeps up to date itself (waves, counts, packings): what it maintains can't be changed by
editing the document in the desk. WareFlow's own code saves them with doc.flags.wms_engine set."""


def keep_system_values(doc, tables=(), fields=()) -> None:
	if doc.is_new() or doc.flags.wms_engine:
		return
	before = doc.get_doc_before_save()
	if not before:
		return
	for table in tables:
		doc.set(table, list(before.get(table) or []))
	for field in fields:
		doc.set(field, before.get(field))
