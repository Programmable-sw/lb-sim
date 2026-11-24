#ifndef PRETRIM_POOLED_EVENT_H
#define PRETRIM_POOLED_EVENT_H
#include "eventlist.h"
#include <functional>
#include <utility>
#include <vector>
namespace pretrim {
// LoggedManager retains every registered EventSource pointer. Reuse temporary
// callback sources so its registry grows with peak concurrency, not event count.
// Keep sources alive for the process lifetime, as required by that registry.
class PooledEvent : public EventSource {
 public:
  static void schedule(EventList& events, simtime_picosec at, std::function<void()> action) {
   auto& idle=pool();
   PooledEvent* source;
   if(idle.empty())source=new PooledEvent(events);
   else{source=idle.back();idle.pop_back();}
   source->action_=std::move(action);
   if(events.sourceIsPendingGetHandle(*source,at)==events.nullHandle()){
    // The event list rejects callbacks at or beyond its observation cutoff.
    source->action_=nullptr;
    idle.push_back(source);
   }
  }
  void doNextEvent() override {
   // Do not recycle this source until its callback returns: callbacks can
   // schedule other callbacks at the same timestamp (FIFO insertion order).
   auto action=std::move(action_);
   action();
   action_=nullptr;
   pool().push_back(this);
  }
 private:
  explicit PooledEvent(EventList& events):EventSource(events,"pfc-pretrim-event"){}
  static std::vector<PooledEvent*>& pool(){static std::vector<PooledEvent*> idle;return idle;}
  std::function<void()> action_;
};
}
#endif
