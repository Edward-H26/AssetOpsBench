"""The progress of the work orders on the AssetOpsBench rows with a clock: the list of the open orders that the receipt line of
every answer carries, and the reply of an accepted order (CausalDiagnosis/docs/designs/waits-and-notices.md, section 4.14).

Everything here is a function of what the environment publishes, the envelope of a step and the stored documents of the
wo server, so the module imports nothing of the engine and holds no hidden field of an order. The list keeps the fields of the
public view of an order (WorkOrder.public of the engine) that an open order fills, closed_t left out since an open order has
none. DOCUMENT_STATUS names, in one place, the document status that the producer writes when an order takes a status word of the
list (episode_documents.Producer), and the briefing of the rows states the two beside each other (aob_briefing.py).
"""
ORDER_FIELDS = ("id", "component", "created_t", "expected_close_t", "status")
DOCUMENT_STATUS = {"open": "APPR", "in_repair": "INPRG"}  # the status word of a listed order -> the status of its document
ACCEPTED = "accepted"  # the operation status of an order that is open at the end of its own call
COMPLETED = "completed"  # the operation status of an order that closed inside its own call


def open_work_orders(envelope):
    """The open work orders of the envelope of a step, each restricted to ORDER_FIELDS."""
    return [{field: order[field] for field in ORDER_FIELDS} for order in envelope["open_work_orders"]]


def accepted_reply(body, order_id, envelope, document):
    """The reply of generate_work_order once the store is synchronized: the body of the wo server with the status and the nested
    work_order of the stored document, as get_workorder returns the order in the same cycle, the operation status, accepted while
    the order is in the open list of the envelope and completed when it is not, the expected close of its row there, and a message
    that states the id, the status and the close."""
    row = next((order for order in open_work_orders(envelope) if order["id"] == order_id), None)
    status = document["status"]
    if row is None:
        close, operation, message = None, COMPLETED, f"Work order {order_id} completed with status {status}."
    else:
        close, operation = row["expected_close_t"], ACCEPTED
        message = f"Work order {order_id} accepted with status {status}. It is pending and is expected to close at cycle {close}."
    return {**body, "status": status, "work_order": document, "message": message, "operation_status": operation, "expected_close_t": close}
