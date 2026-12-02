#pragma once
#include <cstdint>
#include <functional>
#include <map>
#include <stdexcept>
#include <tuple>
#include <vector>
namespace astra_rdma {
// Matching is per message, not a single overwritten callback per tag.
// Terminal records are retained within a hard, per-run limit for deduplication.
class MessageMatcher {
    using Base=std::tuple<int,int,int,uint64_t>;
    using Key=std::tuple<int,int,int,uint64_t,uint64_t>;
    struct Entry {
        std::function<void()> tx,rx;
        bool posted_send=false,posted_recv=false,sent=false,received=false,rx_called=false;
    };
    size_t limit_,recv_count_=0;
    std::map<Base,uint64_t> send_seq_,recv_seq_;
    std::map<Key,Entry> entries_;
    std::vector<Key> tokens_;
    static Key key(const Base& b,uint64_t ordinal) {
        return std::tuple_cat(b,std::make_tuple(ordinal));
    }
    void deliver(Entry& e) {
        if(e.posted_recv && e.received && !e.rx_called) {
            e.rx_called=true; auto fn=std::move(e.rx); fn();
        }
    }
public:
    explicit MessageMatcher(size_t limit):limit_(limit){}
    uint64_t send(int src,int dst,int tag,uint64_t bytes,std::function<void()> fn) {
        if(tokens_.size()>=limit_)throw std::runtime_error("RDMA message capacity exceeded");
        Base b{src,dst,tag,bytes}; auto k=key(b,send_seq_[b]++);
        auto& e=entries_[k]; e.posted_send=true; e.tx=std::move(fn);
        tokens_.push_back(k); return tokens_.size()-1;
    }
    void recv(int src,int dst,int tag,uint64_t bytes,std::function<void()> fn) {
        if(recv_count_>=limit_)throw std::runtime_error("RDMA receive capacity exceeded");
        ++recv_count_; Base b{src,dst,tag,bytes}; auto k=key(b,recv_seq_[b]++);
        auto& e=entries_[k]; e.posted_recv=true; e.rx=std::move(fn); deliver(e);
    }
    void sent(uint64_t token) {
        auto& e=entries_.at(tokens_.at(token));
        if(e.sent)return;
        e.sent=true; auto fn=std::move(e.tx); fn();
    }
    void received(uint64_t token) {
        auto& e=entries_.at(tokens_.at(token)); e.received=true; deliver(e);
    }
    size_t pending()const {
        size_t n=0;for(const auto& kv:entries_) {
            const auto& e=kv.second;
            if(!e.posted_send || !e.sent || !e.received || !e.rx_called)++n;
        }return n;
    }
    size_t sends()const{return tokens_.size();}
};
}
