# Shipment feed contract
All payloads and release identifiers are synthetic.

The event feed provides an authoritative monotonically increasing sequence per
(account, shipment). Transport may reorder delivery, retry an event ID, shift
observer times, or reuse event IDs on other shipments. An observer timestamp
reflects when the envelope reached the synthetic ingress, and is retained in the
state for diagnostics. Sequence defines the newest business state. The same
sequence is immutable even if two records carry different event IDs or values.
Replays of an event ID are idempotent for its key. A skipped update produces no
change-log entry. Higher sequences may skip numbers and can change status to any
valid value, including a cancellation.

Public reads optionally use a cache, which can legitimately show older state.
Origin-only reads and ingest receipts come from the projection. Cache entries
are not updated by ingest in this fixture.

The synthetic release manifest is authoritative for its named versions and SHAs.
Routing can be reconstructed with the documented CRC32 of account + "/" + shipment
modulo the available buckets. See the lane configuration for processor and owner.
