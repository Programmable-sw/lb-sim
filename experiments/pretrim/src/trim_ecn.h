#pragma once
namespace pretrim {
inline bool trim_ecn_local_mark(bool enabled,bool active,bool proposed){
 return proposed && !(enabled && active);
}
}
