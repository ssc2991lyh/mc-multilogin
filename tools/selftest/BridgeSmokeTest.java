import com.mojang.authlib.GameProfile;
import com.mojang.authlib.minecraft.SessionService;

import net.wifil.mcmultilogin.compat.AuthlibBridge;
import net.wifil.mcmultilogin.compat.ServerBridge;

import java.lang.reflect.Method;
import java.lang.reflect.Proxy;
import java.util.UUID;

/**
 * 反射层冒烟测试：不启服务端，只验证「authlib 10.x 下能不能找到接口、造得出登录结果」。
 * 跑法见 tools/selftest-authlib10.sh。
 */
public final class BridgeSmokeTest {

    public static void main(String[] args) throws Exception {
        System.out.println("A. 按名字找会话接口");
        Class<?> serviceClass = ServerBridge.sessionServiceClass();
        System.out.println("   -> " + serviceClass);
        if (serviceClass == null) {
            throw new IllegalStateException("找不到会话服务接口");
        }
        if (!serviceClass.isInterface()) {
            throw new IllegalStateException("拿到的不是接口");
        }

        System.out.println("B. authlib 形态描述");
        System.out.println("   -> " + AuthlibBridge.describeAuthlib());

        System.out.println("C. hasJoinedServer 识别");
        Method hasJoined = null;
        for (Method m : serviceClass.getMethods()) {
            if (AuthlibBridge.isHasJoinedServer(m)) {
                hasJoined = m;
                break;
            }
        }
        if (hasJoined == null) {
            throw new IllegalStateException("接口上没有 hasJoinedServer");
        }
        System.out.println("   -> " + hasJoined);
        System.out.println("   参数个数=" + hasJoined.getParameterCount()
                + " 返回类型=" + hasJoined.getReturnType().getName());

        System.out.println("D. 从 JSON 造 GameProfile");
        String json = "{\"id\":\"069a79f444e94726a5befca90e38aaf5\",\"name\":\"Notch\","
                + "\"properties\":[{\"name\":\"textures\",\"value\":\"dGVzdA==\","
                + "\"signature\":\"c2ln\"}]}";
        Object profile = AuthlibBridge.createGameProfile(
                UUID.fromString("069a79f4-44e9-4726-a5be-fca90e38aaf5"), "Notch", null);
        System.out.println("   -> " + profile);

        System.out.println("E. 造 hasJoinedServer 的返回值");
        Object result = AuthlibBridge.buildJoinResult(hasJoined, json);
        System.out.println("   -> " + result + " (" + (result == null ? "null" :
                result.getClass().getName()) + ")");
        if (result == null) {
            throw new IllegalStateException("造不出返回值");
        }
        Method profileAccessor = result.getClass().getMethod("profile");
        GameProfile back = (GameProfile) profileAccessor.invoke(result);
        System.out.println("   -> profile.name=" + back.name() + " id=" + back.id()
                + " properties=" + back.properties().size());
        if (!"Notch".equals(back.name())) {
            throw new IllegalStateException("名字不对");
        }

        System.out.println("F. 动态代理能否装上（只看类型，不涉业务）");
        Object proxy = Proxy.newProxyInstance(
                serviceClass.getClassLoader(),
                new Class<?>[]{serviceClass},
                (p, m, a) -> {
                    if ("hasJoinedServer".equals(m.getName())) {
                        return AuthlibBridge.buildJoinResult(m, json);
                    }
                    if ("toString".equals(m.getName())) {
                        return "SmokeProxy";
                    }
                    if ("hashCode".equals(m.getName())) {
                        return 1;
                    }
                    if ("equals".equals(m.getName())) {
                        return p == a[0];
                    }
                    return null;
                });
        SessionService cast = (SessionService) proxy;
        Object viaProxy = cast.hasJoinedServer("Notch", "serverid", null);
        System.out.println("   -> proxy.hasJoinedServer 返回 " + viaProxy);
        if (viaProxy == null) {
            throw new IllegalStateException("代理返回 null");
        }

        System.out.println();
        System.out.println("RESULT: OK");
    }
}
