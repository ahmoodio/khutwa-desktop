"""Agenda search and filters, independent of the desktop toolkit."""
import unicodedata


def normalize(text):
    text = "".join(c for c in unicodedata.normalize("NFKD", text)
                   if not unicodedata.combining(c) and c != "ـ")
    return text.casefold().replace("ى", "ي").translate(
        str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789"))


def matches(event, schedule, completed, *, query="", subject=None,
            status="all", hide_breaks=False):
    if hide_breaks and event.kind == "break":
        return False
    if subject and event.subject != subject:
        return False
    if status != "all":
        if not event.is_work:
            return False
        if status == "done" and event.id not in completed:
            return False
        if status == "pending" and (event.id in completed or event.id in schedule.retired_work_ids):
            return False
    haystack = normalize(" ".join((schedule.name(event), event.title,
                                   event.pages, event.target)))
    return all(word in haystack for word in normalize(query).split())
