package net.wifil.mcmultilogin.session;

import net.wifil.mcmultilogin.MultiLoginPlugin;
import net.wifil.mcmultilogin.api.LoginApiClient;
import net.wifil.mcmultilogin.service.VerifyService;

import java.io.IOException;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ConcurrentMap;
import java.util.logging.Level;

/**
 * 离线模式下的兜底验证器（2026-10-08 新增）。
 *
 * <p><b>为什么需要它</b>：本插件的核心机制是代理替换
 * {@code MinecraftSessionService#hasJoinedServer}，而 Paper 只在
 * {@code online-mode=true} 时才会调用该方法。一旦服务端设成
 * {@code online-mode=false}，服务器<b>根本不会问</b>，代理装上了也是空转——
 * 结果就是所有玩家畅通无阻，防黑卡/防离线的初衷完全失效。</p>
 *
 * <p>本类在 {@code online-mode=false} 时接管验证：Netty 入站抓到玩家名后
 * 主动调用认证服务（{@link VerifyService}）拿正版 UUID，记到
 * {@link #VERIFIED}，供后续改写 profile 使用。</p>
 *
 * <p><b>为什么不能只看 online-mode 就放行</b>：验证结果是 UUID，
 * 而离线模式下服务器发的是 {@code OfflinePlayer:<name>} 派生的离线 UUID。
 * 两者不一致会导致「玩家档案消失」、白名单/权限/皮肤全部错位。
 * 所以必须由本类补上这一环。</p>
 *
 * <p>失败策略与 {@link LoginSessionHandler} 一致：<b>fail-open</b>。
 * 只有认证服务<b>明确拒绝</b>时才记录拒绝，交给调用方踢人；
 * 网络异常等一律放行，绝不因我们自己的问题把玩家挡在门外。</p>
 */
public final class OfflineModeVerifier {

    /** 已验证的玩家名（小写）-> 正版 UUID。供 profile 改写时查询。 */
    private static final ConcurrentMap<String, UUID> VERIFIED = new ConcurrentHashMap<String, UUID>();

    /** 已确认被认证服务拒绝的玩家名（小写）。 */
    private static final ConcurrentMap<String, String> REJECTED = new ConcurrentHashMap<String, String>();

    /** 验证失败次数（供状态命令展示）。 */
    private static volatile long failures = 0L;

    private OfflineModeVerifier() {
    }

    /**
     * 离线模式下的登录验证入口。由 Netty 入站（抓到 Hello 包）调用。
     *
     * @param username 玩家自报的名字（已通过合法性校验）
     * @param remote   远端地址，用于传给认证服务做 IP 风控（可为 null）
     */
    public static void verify(String username, java.net.SocketAddress remote) {
        MultiLoginPlugin plugin = MultiLoginPlugin.instance();
        if (plugin == null) {
            return;
        }
        VerifyService svc = plugin.verifyService();
        if (svc == null) {
            // 未配置任何 method -> 本插件有意不接管登录，保持原版行为
            return;
        }

        String key = username.toLowerCase(java.util.Locale.ROOT);
        if (REJECTED.containsKey(key)) {
            return;
        }
        if (VERIFIED.containsKey(key)) {
            return;
        }

        // serverId 参数：本插件在离线模式下没有服务端共享密钥，
        // 用固定占位值即可（皮肤站的 hasJoined 不校验它，
        // 只在「玩家此刻是否在线」时才有意义）。
        String serverId = "mcmultilogin-offline-check";
        InetAddress addr = null;
        if (remote instanceof InetSocketAddress) {
            addr = ((InetSocketAddress) remote).getAddress();
        }

        try {
            LoginApiClient.ApiResult r = svc.hasJoined(username, serverId, addr, true);
            if (r == null) {
                // VerifyService 未配置 method
                return;
            }
            if (r.isSuccess()) {
                UUID real = parseUuid(r.body());
                if (real != null) {
                    VERIFIED.put(key, real);
                    plugin.getLogger().info("[MultiLogin][离线验证] <" + username + "> 已验证 -> " + real);
                } else {
                    failures++;
                    plugin.getLogger().warning("[MultiLogin][离线验证] <" + username
                            + "> 验证通过但响应里没有 UUID，按原版放行。响应：" + abbreviate(r.body()));
                }
            } else if (r.isForbidden()) {
                failures++;
                String msg = describe(r);
                REJECTED.put(key, msg);
                // 把原因写进pendingErrors，出站断开包会替换成这条详细消息
                plugin.pendingErrors().put(key, msg);
                plugin.getLogger().info("[MultiLogin][离线验证] 拒绝 " + username + "：" + msg);
            } else {
                failures++;
                plugin.getLogger().info("[MultiLogin][离线验证] <" + username
                        + "> 服务返回 " + r.statusCode() + "，本次放行（fail-open）");
            }
        } catch (IOException e) {
            failures++;
            plugin.log().log(Level.WARNING,
                    "[MultiLogin][离线验证] 认证服务不可达，放行 " + username, e);
        } catch (Throwable t) {
            failures++;
            plugin.log().log(Level.WARNING,
                    "[MultiLogin][离线验证] 验证异常，放行 " + username, t);
        }
    }

    /** 取某玩家已验证到的正版 UUID；没有则返回 null（调用方应保持原样）。 */
    public static UUID verified(String username) {
        if (username == null) {
            return null;
        }
        return VERIFIED.get(username.toLowerCase(java.util.Locale.ROOT));
    }

    /** 某玩家是否已被认证服务明确拒绝。 */
    public static boolean isRejected(String username) {
        if (username == null) {
            return false;
        }
        return REJECTED.containsKey(username.toLowerCase(java.util.Locale.ROOT));
    }

    /** 取拒绝原因。 */
    public static String rejectReason(String username) {
        if (username == null) {
            return null;
        }
        return REJECTED.get(username.toLowerCase(java.util.Locale.ROOT));
    }

    public static int verifiedCount() {
        return VERIFIED.size();
    }

    public static int rejectedCount() {
        return REJECTED.size();
    }

    public static long failureCount() {
        return failures;
    }

    /** 清空所有记录（/multilogin reload 或热卸载时用）。 */
    public static void reset() {
        VERIFIED.clear();
        REJECTED.clear();
        failures = 0L;
    }

    // ------------------------------------------------------------------ 工具

    /**
     * 从认证服务响应里取 UUID。
     *
     * <p>MC-MultiLogin 的响应不是标准 Mojang GameProfile，实测是：
     * <pre>{"name":"X","uuid":"7840d39482ec41e1885e780c8dbf6605", ...}</pre>
     * 字段名是 {@code uuid}（32 位无连字符）；同时兼容标准 GameProfile
     * 的 {@code id}（36 位带连字符）。</p>
     */
    static UUID parseUuid(String body) {
        if (body == null || body.isEmpty()) {
            return null;
        }
        try {
            com.google.gson.JsonObject o = new com.google.gson.Gson()
                    .fromJson(body, com.google.gson.JsonObject.class);
            if (o == null) {
                return null;
            }
            if (o.has("uuid") && o.get("uuid").isJsonPrimitive()) {
                UUID u = loose(o.get("uuid").getAsString());
                if (u != null) {
                    return u;
                }
            }
            if (o.has("id") && o.get("id").isJsonPrimitive()) {
                return loose(o.get("id").getAsString());
            }
            return null;
        } catch (Throwable t) {
            return null;
        }
    }

    /** 32 位裸 hex / 36 位带连字符都接受。 */
    private static UUID loose(String s) {
        if (s == null) {
            return null;
        }
        String hex = s.trim().replace("-", "");
        if (hex.length() != 32) {
            return null;
        }
        try {
            long most = Long.parseUnsignedLong(hex.substring(0, 16), 16);
            long least = Long.parseUnsignedLong(hex.substring(16), 16);
            return new UUID(most, least);
        } catch (NumberFormatException e) {
            return null;
        }
    }

    private static String describe(LoginApiClient.ApiResult r) {
        try {
            net.wifil.mcmultilogin.api.ErrorResponse e =
                    net.wifil.mcmultilogin.api.LoginApiClient.parseError(r.body());
            if (e != null) {
                // 优先用认证服务给的中文明细（config.json 的 errorMessages 里配好的文案）
                if (e.getErrorMessage() != null && !e.getErrorMessage().trim().isEmpty()) {
                    return e.getErrorMessage();
                }
                if (e.getCause() != null) {
                    return e.getCause();
                }
            }
        } catch (Throwable ignored) {
            // 解析失败就用通用文案
        }
        return "验证失败";
    }

    private static String abbreviate(String s) {
        if (s == null) {
            return "(null)";
        }
        String t = s.replaceAll("[\\r\\n]+", " ");
        return t.length() <= 200 ? t : t.substring(0, 200) + "...";
    }
}