// Per-extension environment selection. All access is on Chromium's UI thread.
#ifndef EXTENSIONS_BROWSER_BLUEBEAN_SCOPE_H_
#define EXTENSIONS_BROWSER_BLUEBEAN_SCOPE_H_

#include <string>
#include <string_view>

#include "base/values.h"

namespace content {
class BrowserContext;
class RenderFrameHost;
class StoragePartitionConfig;
class WebContents;
}

namespace extensions::bluebean {

// Absence of this extension-local preference means all environments. An empty
// selection (e.g. a deleted environment) must never become "all" implicitly.
inline constexpr char kEnvironmentPref[] = "bluebean_environment_ids";
using OwnerResolver = std::string (*)(content::BrowserContext*, const std::string&);
using TabResolver = content::WebContents* (*)(content::BrowserContext*, int);
inline constexpr int kActiveTab = -2147483647;

void SetResolvers(OwnerResolver owner, TabResolver tab);
bool AllowsPartition(content::BrowserContext* context,
                     const std::string& id,
                     const content::StoragePartitionConfig& config);
bool AllowsPage(content::WebContents* page, const std::string& id);
bool AllowsTab(content::BrowserContext* context, const std::string& id, int tab_id);
bool AllowsCall(content::BrowserContext* context,
                const std::string& id,
                content::RenderFrameHost* sender,
                std::string_view method,
                const base::ListValue& args);
bool AllowsEvent(content::BrowserContext* context,
                 const std::string& id,
                 std::string_view name,
                 const base::ListValue& args);

}  // namespace extensions::bluebean
#endif  // EXTENSIONS_BROWSER_BLUEBEAN_SCOPE_H_
