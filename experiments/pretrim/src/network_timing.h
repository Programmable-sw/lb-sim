#ifndef PRETRIM_NETWORK_TIMING_H
#define PRETRIM_NETWORK_TIMING_H
#include <cstdint>
namespace pretrim {
// NIC -> Leaf -> Spine -> Leaf -> NIC, and the reverse feedback path.
// REPS unloaded RTT includes data and ACK serialization, excluding NIC service and queueing.
constexpr uint64_t NETWORK_PROPAGATION_NS=1000;
constexpr uint64_t NETWORK_PIPELINE_NS=0;
constexpr uint64_t NETWORK_RATE_GBPS=400;
// REPS main_uec default MTU is the full simulated packet size.
constexpr uint64_t NETWORK_DATA_WIRE_BYTES=4150;
constexpr uint64_t NETWORK_HEADER_BYTES=64;
constexpr uint64_t NETWORK_PAYLOAD_BYTES=NETWORK_DATA_WIRE_BYTES-NETWORK_HEADER_BYTES;
constexpr uint64_t packet_count(uint64_t bytes){return bytes/NETWORK_PAYLOAD_BYTES+(bytes%NETWORK_PAYLOAD_BYTES!=0);}
constexpr uint64_t payload_before(uint64_t bytes,uint64_t seq){return seq>=packet_count(bytes)?bytes:seq*NETWORK_PAYLOAD_BYTES;}
constexpr uint64_t packet_payload(uint64_t bytes,uint64_t seq){return payload_before(bytes,seq+1)-payload_before(bytes,seq);}
constexpr uint64_t NETWORK_ACK_WIRE_BYTES=64;
constexpr uint64_t NETWORK_ONE_WAY_HOPS=4;
constexpr uint64_t NETWORK_PROPAGATION_RTT_PS=2*(NETWORK_ONE_WAY_HOPS*NETWORK_PROPAGATION_NS+3*NETWORK_PIPELINE_NS)*1000;
constexpr uint64_t NETWORK_SERIALIZATION_RTT_PS=NETWORK_ONE_WAY_HOPS*(NETWORK_DATA_WIRE_BYTES+NETWORK_ACK_WIRE_BYTES)*8000/NETWORK_RATE_GBPS;
constexpr uint64_t NETWORK_RTT_PS=NETWORK_PROPAGATION_RTT_PS+NETWORK_SERIALIZATION_RTT_PS;
constexpr uint64_t NETWORK_BDP_BYTES=NETWORK_RTT_PS*NETWORK_RATE_GBPS/8000;
constexpr uint64_t network_bdp_bytes(uint64_t rtt_ps=NETWORK_RTT_PS){
 return rtt_ps*NETWORK_RATE_GBPS/8000;
}
constexpr uint64_t network_bdp_packets(uint64_t payload,uint64_t rtt_ps=NETWORK_RTT_PS){
 return network_bdp_bytes(rtt_ps)/payload;
}
constexpr uint64_t network_bdp_wire_packets(uint64_t wire,uint64_t rtt_ps=NETWORK_RTT_PS){
 return (rtt_ps*NETWORK_RATE_GBPS+8000*wire-1)/(8000*wire);
}
}
#endif
