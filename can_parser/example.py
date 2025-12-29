# example.py
from can_parser import CanProtocolParser

# 创建解析器
parser = CanProtocolParser("protocols.json")

# 模拟接收到的两帧数据（你可以替换成真实数据）
test_frames = [
    {
        "id": 0x18C4E1EF,
        "data": bytes([0xE8, 0x03, 0xFE, 0xFF, 0xD0, 0x07, 0x05, 0x0F])  # bms_Infor 示例
    },
    {
        "id": 0x18C4E2EF,
        "data": bytes([0x64, 0x00, 0x00, 0x96, 0x8C, 0x00, 0x30, 0x64])  # bms_flag_Infor 示例
    }
]

for frame in test_frames:
    parsed = parser.parse(frame["id"], frame["data"])
    if parsed:
        print(f"\n✅ 解析 CAN ID {parsed['_can_id']}:")
        for key, val in parsed.items():
            if not key.startswith("_"):
                print(f"  {key}: {val}")
    else:
        print(f"❌ 未知 CAN ID: {hex(frame['id'])}")