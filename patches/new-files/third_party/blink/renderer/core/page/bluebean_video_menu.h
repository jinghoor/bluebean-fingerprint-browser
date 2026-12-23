// Resolve the post under a TikTok right-click without running page scripts or
// modifying the document. Called only for mouse gestures in the main frame.
#ifndef THIRD_PARTY_BLINK_RENDERER_CORE_PAGE_BLUEBEAN_VIDEO_MENU_H_
#define THIRD_PARTY_BLINK_RENDERER_CORE_PAGE_BLUEBEAN_VIDEO_MENU_H_

#include "third_party/blink/renderer/core/dom/element_traversal.h"
#include "third_party/blink/renderer/core/html/html_anchor_element.h"
#include "third_party/blink/renderer/core/html_names.h"
#include "third_party/blink/renderer/core/layout/hit_test_result.h"
#include "third_party/blink/renderer/platform/weborigin/kurl.h"
#include "third_party/blink/renderer/platform/wtf/text/ascii_ctype.h"
#include "third_party/blink/renderer/platform/wtf/text/character_visitor.h"
#include "third_party/blink/renderer/platform/wtf/text/strcat.h"

namespace blink::bluebean {

inline bool IsTikTokPage(const KURL& url) {
  if (!url.IsValid() || !url.ProtocolIs("https") || url.HasPort() ||
      !url.User().empty() || !url.Pass().empty()) {
    return false;
  }
  const auto host = url.Host();
  return host == "www.tiktok.com" || host == "tiktok.com" ||
         host == "m.tiktok.com";
}

inline bool IsTikTokNumber(StringView value) {
  return !value.empty() && value.length() <= 20 &&
         VisitCharacters(value, [](auto chars) {
           for (auto ch : chars) {
             if (!IsAsciiDigit(ch)) {
               return false;
             }
           }
           return true;
         });
}

inline String TikTokPostId(const KURL& url) {
  if (!IsTikTokPage(url)) {
    return {};
  }
  StringView path = url.GetPath();
  if (path.ends_with('/')) {
    path.remove_suffix(1);
  }
  if (path.starts_with("/@")) {
    const auto separator = path.find('/', 2);
    if (separator == StringView::npos) {
      return {};
    }
    path.remove_prefix(separator);
  } else if (path.starts_with("/share/video/")) {
    path.remove_prefix(6);
  }
  if (!path.starts_with("/video/") && !path.starts_with("/photo/")) {
    return {};
  }
  path.remove_prefix(7);
  if (!IsTikTokNumber(path) || path.starts_with('0')) {
    return {};
  }
  return path.ToString();
}

inline bool IsTikTokCard(StringView label) {
  return label == "user-post-item" || label == "explore-item" ||
         label == "search_top-item" || label == "search_video-item" ||
         label == "search-card-video-container" || label == "feed-video" ||
         label == "explore-hero-preview" ||
         label.starts_with("explore-hero-card-");
}

inline bool IsTikTokMedia(const Element& element) {
  return element.HasTagName(html_names::kImgTag) ||
         element.HasTagName(html_names::kVideoTag) ||
         element.HasTagName(html_names::kCanvasTag);
}

// A poster or hover player can be inside an ordinary link. A transparent
// sibling overlay can also cover it. Never search outside the closest card.
inline KURL TikTokVideoLink(HitTestResult& hit) {
  Element* target = hit.InnerElement();
  if (!target || hit.IsContentEditable() || target->IsInUserAgentShadowRoot()) {
    return {};
  }
  const AtomicString marker("data-e2e");
  Element* card = nullptr;
  HTMLAnchorElement* direct = nullptr;
  bool media = false;
  unsigned depth = 0;
  for (Element* e = target; e && ++depth <= 24; e = e->parentElement()) {
    const auto& role = e->FastGetAttribute(html_names::kRoleAttr);
    const bool is_card = IsTikTokCard(e->getAttribute(marker));
    if (e->IsFormControlElement() || role == "slider" || role == "textbox" ||
        role == "menuitem" || role == "switch" || role == "checkbox" ||
        (role == "button" && !is_card && !e->IsLink())) {
      return {};
    }
    media |= IsTikTokMedia(*e);
    if (e->IsLink()) {
      if (direct) {
        return {};
      }
      direct = DynamicTo<HTMLAnchorElement>(e);
      if (!direct) {
        return {};
      }
    }
    if (!card && is_card) {
      card = e;
    }
    if ((direct && (media || card)) || (card && !hit.URLElement())) {
      break;
    }
  }

  if (direct) {
    // Leave text-only links in messages and comments to the page.
    if (!media && !card) {
      unsigned count = 0;
      for (Element& child : ElementTraversal::DescendantsOf(*direct)) {
        if (++count > 96) {
          return {};
        }
        if (IsTikTokMedia(child)) {
          media = true;
          break;
        }
      }
      if (!media) {
        return {};
      }
    }
    const KURL url = direct->Href();
    if (TikTokPostId(url).empty()) {
      return {};
    }
    hit.SetURLElement(direct);
    return url;
  }
  if (!card || hit.URLElement()) {
    return {};
  }

  // When a virtualized card is reused the poster, player and link may refer
  // to different posts for a frame. Do not guess which one the user meant.
  String player_id = card->getAttribute(AtomicString("data-player-item-id"));
  HTMLAnchorElement* link = nullptr;
  KURL url;
  String link_id;
  unsigned count = 0;
  for (Element& child : ElementTraversal::DescendantsOf(*card)) {
    if (++count > 192) {
      return {};
    }
    if (auto* anchor = DynamicTo<HTMLAnchorElement>(child);
        anchor && anchor->IsLink()) {
      const KURL href = anchor->Href();
      const String id = TikTokPostId(href);
      if (!id.empty()) {
        if (link && url != href) {
          return {};
        }
        link = anchor;
        link_id = id;
        url = href;
      }
    }
    StringView wrapper = child.GetIdAttribute();
    if (!wrapper.starts_with("xgwrapper-")) {
      continue;
    }
    wrapper.remove_prefix(10);
    const auto separator = wrapper.find('-');
    if (separator == StringView::npos ||
        !IsTikTokNumber(wrapper.substr(0, separator))) {
      continue;
    }
    const auto id = wrapper.substr(separator + 1);
    if (!IsTikTokNumber(id) || id.length() < 15 || id.starts_with('0') ||
        (!player_id.empty() && player_id != id)) {
      return {};
    }
    player_id = id.ToString();
  }
  if (link) {
    if (!player_id.empty() && player_id != link_id) {
      return {};
    }
    hit.SetURLElement(link);
    return url;
  }

  // A feed player can have no anchor. Use only a full numeric post ID,
  // never a blob URL or the expiring media source.
  if (player_id.length() < 15 || player_id.starts_with('0') ||
      !IsTikTokNumber(player_id)) {
    return {};
  }
  return KURL(StrCat({"https://www.tiktok.com/share/video/", player_id, "/"}));
}

}  // namespace blink::bluebean

#endif  // THIRD_PARTY_BLINK_RENDERER_CORE_PAGE_BLUEBEAN_VIDEO_MENU_H_
