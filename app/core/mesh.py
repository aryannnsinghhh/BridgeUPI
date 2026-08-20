from dataclasses import dataclass
from threading import Lock

from app.core.schemas import MeshPacket


# Device id -> seconds after "flush" at which that phone reaches open sky and
# gets a signal. A device missing from this map never comes online.
#
# Nothing is a bridge by default: every phone starts underground, and the caller
# decides who walks out and when via POST /api/mesh/bridges.
DEFAULT_INTERNET_SCHEDULE: dict[str, float] = {}


class VirtualDevice:
    def __init__(self, device_id: str, internet_at_seconds: float | None = None) -> None:
        self.device_id = device_id
        self.internet_at_seconds = internet_at_seconds
        self._held_packets: dict[str, MeshPacket] = {}

    @property
    def has_internet(self) -> bool:
        return self.internet_at_seconds is not None

    def hold(self, packet: MeshPacket) -> None:
        self._held_packets.setdefault(packet.packetId, packet)

    def holds(self, packet_id: str) -> bool:
        return packet_id in self._held_packets

    def packet_count(self) -> int:
        return len(self._held_packets)

    def held_packets(self) -> list[MeshPacket]:
        return list(self._held_packets.values())

    def clear(self) -> None:
        self._held_packets.clear()


@dataclass(frozen=True)
class BridgeUpload:
    bridge_node_id: str
    packet: MeshPacket


@dataclass(frozen=True)
class ScheduledUpload:
    bridge_node_id: str
    at_seconds: float
    packet: MeshPacket


class MeshSimulator:
    def __init__(self) -> None:
        self._lock = Lock()
        self.devices = {
            "phone-sender": VirtualDevice("phone-sender"),
            "phone-stranger1": VirtualDevice("phone-stranger1"),
            "phone-stranger2": VirtualDevice("phone-stranger2"),
            "phone-stranger3": VirtualDevice("phone-stranger3"),
            "phone-stranger4": VirtualDevice("phone-stranger4"),
        }
        self._apply_schedule_locked(DEFAULT_INTERNET_SCHEDULE)

    def inject(self, sender_device_id: str, packet: MeshPacket) -> None:
        with self._lock:
            if sender_device_id not in self.devices:
                raise ValueError(f"Unknown device: {sender_device_id}")
            self.devices[sender_device_id].hold(packet)

    def state(self) -> list[dict]:
        with self._lock:
            return [
                {
                    "deviceId": device.device_id,
                    "hasInternet": device.has_internet,
                    "onlineAtSeconds": device.internet_at_seconds,
                    "packetCount": device.packet_count(),
                    "packetIds": [packet.packetId[:8] for packet in device.held_packets()],
                }
                for device in self.devices.values()
            ]

    def gossip_once(self) -> dict:
        with self._lock:
            transfers = 0
            device_list = list(self.devices.values())
            snapshot = {device.device_id: device.held_packets() for device in device_list}
            for src in device_list:
                for packet in snapshot[src.device_id]:
                    if packet.ttl <= 0:
                        continue
                    for dst in device_list:
                        if dst is src or dst.holds(packet.packetId):
                            continue
                        dst.hold(
                            MeshPacket(
                                packetId=packet.packetId,
                                ttl=packet.ttl - 1,
                                createdAt=packet.createdAt,
                                ciphertext=packet.ciphertext,
                            )
                        )
                        transfers += 1
            return {"transfers": transfers, "deviceCounts": self.snapshot_map_locked()}

    def snapshot_map_locked(self) -> dict[str, int]:
        return {device.device_id: device.packet_count() for device in self.devices.values()}

    def configure_internet(self, schedule: dict[str, float]) -> None:
        """Decide which phones reach open sky, and how many seconds in."""
        with self._lock:
            unknown = sorted(set(schedule) - set(self.devices))
            if unknown:
                raise ValueError(f"Unknown devices: {unknown}")
            negative = sorted(key for key, value in schedule.items() if value < 0)
            if negative:
                raise ValueError(f"Delay cannot be negative: {negative}")
            self._apply_schedule_locked(schedule)

    def _apply_schedule_locked(self, schedule: dict[str, float]) -> None:
        for device in self.devices.values():
            value = schedule.get(device.device_id)
            device.internet_at_seconds = None if value is None else float(value)

    def internet_schedule(self) -> dict[str, float]:
        with self._lock:
            return {
                device.device_id: device.internet_at_seconds
                for device in self.devices.values()
                if device.has_internet
            }

    def collect_bridge_uploads(self) -> list[BridgeUpload]:
        with self._lock:
            uploads: list[BridgeUpload] = []
            for device in self.devices.values():
                if device.has_internet:
                    uploads.extend(BridgeUpload(device.device_id, packet) for packet in device.held_packets())
            return uploads

    def collect_scheduled_uploads(self) -> list[ScheduledUpload]:
        """Same uploads, but tagged with when that phone gets a signal, earliest first."""
        with self._lock:
            uploads = [
                ScheduledUpload(device.device_id, device.internet_at_seconds, packet)
                for device in self.devices.values()
                if device.has_internet
                for packet in device.held_packets()
            ]
        uploads.sort(key=lambda upload: (upload.at_seconds, upload.bridge_node_id))
        return uploads

    def reset_mesh(self) -> None:
        with self._lock:
            for device in self.devices.values():
                device.clear()
            self._apply_schedule_locked(DEFAULT_INTERNET_SCHEDULE)


mesh_simulator = MeshSimulator()
