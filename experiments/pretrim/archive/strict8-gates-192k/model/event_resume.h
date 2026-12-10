#ifndef PRETRIM_EVENT_RESUME_H
#define PRETRIM_EVENT_RESUME_H
#include <cstdint>
#include <map>
#include <tuple>
#include <vector>
namespace pretrim {
// Picoseconds, like EventList: fixed four-slot Leaf/PG timeline.
class ResumeBatchClock {
 std::map<std::pair<int,int>,uint64_t> bases;
public:
 struct Plan {uint64_t base,due;int batch;};
 static uint32_t source_hash(uint32_t x){x^=x>>16;x*=0x7feb352dU;x^=x>>15;x*=0x846ca68bU;x^=x>>16;return x;}
 Plan plan(int leaf,int pg,int dst,int src,uint64_t now){
  auto key=std::make_pair(leaf,pg);auto it=bases.emplace(key,now).first;
  uint64_t base=it->second;int batch=(source_hash(uint32_t(src))+uint32_t(dst%16))%4;
  uint64_t due=base+uint64_t(batch)*4000000ULL;
  if(due<now)due+=((now-due+16000000ULL-1)/16000000ULL)*16000000ULL;
  return Plan{base,due,batch};
 }
};
class ResumeEpisodes {
public:
 struct Episode{bool paused=false;uint64_t epoch=0;};
 struct Record{int src,spine;uint64_t epoch,last;};
 std::map<std::pair<int,int>,Episode> episodes;
 std::map<std::tuple<int,int,int>,Record> records;
 uint64_t capacity,ttl,overflow=0,expired=0,peak=0;
 ResumeEpisodes(uint64_t cap=4096,uint64_t timeout=2000000000ULL):capacity(cap),ttl(timeout){}
 uint64_t change(int dst,int pg,bool paused){auto&e=episodes[{dst,pg}];if(paused&&!e.paused)++e.epoch;e.paused=paused;return e.epoch;}
 bool can_resume(int dst,int pg,uint64_t epoch)const{auto it=episodes.find({dst,pg});return it!=episodes.end()&&!it->second.paused&&it->second.epoch==epoch;}
 void cleanup(uint64_t now){for(auto i=records.begin();i!=records.end();)if(now-i->second.last>=ttl){i=records.erase(i);++expired;}else ++i;}
 bool record(uint64_t now,int dst,int pg,int src,int spine){cleanup(now);auto e=episodes.find({dst,pg});if(e==episodes.end()||!e->second.paused)return false;auto key=std::make_tuple(dst,pg,src);if(!records.count(key)&&records.size()>=capacity){++overflow;return false;}records[key]=Record{src,spine,e->second.epoch,now};if(records.size()>peak)peak=records.size();return true;}
 std::vector<Record>take(uint64_t now,int dst,int pg,uint64_t epoch){cleanup(now);std::vector<Record>out;if(!can_resume(dst,pg,epoch))return out;for(auto i=records.begin();i!=records.end();)if(std::get<0>(i->first)==dst&&std::get<1>(i->first)==pg){if(i->second.epoch==epoch)out.push_back(i->second);i=records.erase(i);}else ++i;return out;}
 size_t size()const{return records.size();}
};
class ResumeFence {
public:
 uint64_t latest_episode=0,resumed_episode=0,last_sequence=0,gate_episode=0;
 bool nack(uint64_t e){if(!e||e<latest_episode||e<=resumed_episode)return false;latest_episode=e;gate_episode=e;return true;}
 bool resume(uint64_t e,uint64_t seq){if(!e||e<latest_episode||seq<=last_sequence)return false;last_sequence=seq;latest_episode=e;if(e>resumed_episode)resumed_episode=e;bool unlock=gate_episode==e; if(unlock)gate_episode=0;return unlock;}
};
}
#endif
