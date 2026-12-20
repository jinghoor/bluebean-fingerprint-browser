// Trusted chrome://extensions bridge. Only public environment names and ids
// cross the boundary. No profile paths, proxy settings, account data or keys.
#ifndef CHROME_BROWSER_UI_WEBUI_EXTENSIONS_BLUEBEAN_SCOPE_HANDLER_H_
#define CHROME_BROWSER_UI_WEBUI_EXTENSIONS_BLUEBEAN_SCOPE_HANDLER_H_

#include <string>
#include <utility>

#include "base/functional/bind.h"
#include "base/values.h"
#include "chrome/browser/env/addon_scope.h"
#include "chrome/browser/profiles/profile.h"
#include "chrome/common/webui_url_constants.h"
#include "content/public/browser/web_contents.h"
#include "content/public/browser/web_ui.h"
#include "content/public/browser/web_ui_message_handler.h"
#include "content/public/common/url_constants.h"

namespace extensions {

class BlueBeanScopeHandler final : public content::WebUIMessageHandler {
 public:
  void RegisterMessages() override;

 private:
  void Handle(const base::ListValue& args) {
    if (args.empty() || !args[0].is_string()) {
      return;
    }
    AllowJavascript();
    auto reject = [&](const std::string& message) {
      RejectJavascriptCallback(args[0], base::Value(message));
    };
    auto* profile = Profile::FromWebUI(web_ui());
    const auto& url = web_ui()->GetWebContents()->GetLastCommittedURL();
    if (!profile || profile->IsOffTheRecord() ||
        !url.SchemeIs(content::kChromeUIScheme) ||
        url.host() != chrome::kChromeUIExtensionsHost ||
        (args.size() != 1 && args.size() != 4)) {
      reject("此页面不能配置扩展，请重新打开扩展管理页。");
      return;
    }
    auto* prefs = ExtensionPrefs::Get(profile);
    auto* registry = ExtensionRegistry::Get(profile);
    if (!prefs || !registry) {
      reject("扩展服务尚未就绪，请稍后重试。");
      return;
    }
    if (args.size() == 4) {
      if (!args[1].is_string()) {
        reject("请选择有效扩展。");
        return;
      }
      const auto error = env::addons::UpdateScope(profile, args[1].GetString(),
                                                   args[2], args[3]);
      if (!error.empty()) {
        reject(error);
        return;
      }
    }
    base::DictValue scopes;
    for (const auto& extension : registry->GenerateInstalledExtensionsSet()) {
      if (env::addons::CanModify(profile, *extension)) {
        scopes.Set(extension->id(), env::addons::ReadScope(profile, extension->id()));
      }
    }
    base::DictValue result;
    result.Set("envs", env::addons::Environments(profile));
    result.Set("scopes", std::move(scopes));
    ResolveJavascriptCallback(args[0], result);
  }
};
void BlueBeanScopeHandler::RegisterMessages() {
  web_ui()->RegisterMessageCallback(
      "bluebeanExtensionScopes",
      base::BindRepeating(&BlueBeanScopeHandler::Handle,
                          base::Unretained(this)));
}

}  // namespace extensions
#endif  // CHROME_BROWSER_UI_WEBUI_EXTENSIONS_BLUEBEAN_SCOPE_HANDLER_H_
