package io.github.brocadebyte.edunexus.authsdk.resource.interceptors;

import io.github.brocadebyte.edunexus.auth.common.constants.JwtConstants;
import io.github.brocadebyte.edunexus.common.utils.UserContext;
import feign.RequestInterceptor;
import feign.RequestTemplate;

public class FeignRelayUserInterceptor implements RequestInterceptor {
    @Override
    public void apply(RequestTemplate template) {
        Long userId = UserContext.getUser();
        if (userId == null) {
            return;
        }
        template.header(JwtConstants.USER_HEADER, userId.toString());
    }
}
