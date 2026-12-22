package io.github.brocadebyte.edunexus.media.config;

import io.github.brocadebyte.edunexus.media.enums.Platform;
import lombok.Data;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.stereotype.Component;

@Data
@Component
@ConfigurationProperties(prefix = "edunexus.platform")
public class PlatformProperties {
    private Platform file;
    private Platform media;
}
