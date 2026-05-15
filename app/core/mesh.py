from dataclasses import dataclass
from threading import Lock

from app.core.schemas import MeshPacket


class VirtualDevice:
    def __init__(self, device_id: str, has_internet: bool) -> None:
        self.device_id = device_id
        self.has_internet = has_internet
        self._held_packets: dict[str, MeshPacket] = {}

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


class MeshSimulator:
    def __init__(self) -> None:
        self._lock = Lock()
        self.devices = {
            "phone-alice": VirtualDevice("phone-alice", False),
            "phone-stranger1": VirtualDevice("phone-stranger1", False),
            "phone-stranger2": VirtualDevice("phone-stranger2", False),
            "phone-stranger3": VirtualDevice("phone-stranger3", False),
            "phone-bridge": VirtualDevice("phone-bridge", True),
        }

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

    def collect_bridge_uploads(self) -> list[BridgeUpload]:
        with self._lock:
            uploads: list[BridgeUpload] = []
            for device in self.devices.values():
                if device.has_internet:
                    uploads.extend(BridgeUpload(device.device_id, packet) for packet in device.held_packets())
            return uploads

    def reset_mesh(self) -> None:
        with self._lock:
            for device in self.devices.values():
                device.clear()


mesh_simulator = MeshSimulator()
