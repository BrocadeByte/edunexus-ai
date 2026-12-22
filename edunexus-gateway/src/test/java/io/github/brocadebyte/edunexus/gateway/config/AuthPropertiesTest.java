package io.github.brocadebyte.edunexus.gateway.config;

import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertTrue;

class AuthPropertiesTest {

    @Test
    void shouldInitializeDefaultExcludePathsWithoutExternalConfiguration() throws Exception {
        AuthProperties properties = new AuthProperties();

        properties.afterPropertiesSet();

        assertTrue(properties.getExcludePath().contains("/error/**"));
        assertTrue(properties.getExcludePath().contains("/accounts/login"));
        assertTrue(properties.getExcludePath().contains("/accounts/admin/login"));
        assertTrue(properties.getExcludePath().contains("/accounts/refresh"));
        assertTrue(properties.getExcludePath().contains("/jwks"));
    }
}
