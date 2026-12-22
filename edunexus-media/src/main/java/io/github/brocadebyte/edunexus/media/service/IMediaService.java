package io.github.brocadebyte.edunexus.media.service;

import com.baomidou.mybatisplus.extension.service.IService;
import io.github.brocadebyte.edunexus.common.domain.dto.PageDTO;
import io.github.brocadebyte.edunexus.media.domain.dto.MediaDTO;
import io.github.brocadebyte.edunexus.media.domain.dto.MediaUploadResultDTO;
import io.github.brocadebyte.edunexus.media.domain.po.Media;
import io.github.brocadebyte.edunexus.media.domain.query.MediaQuery;
import io.github.brocadebyte.edunexus.media.domain.vo.MediaVO;
import io.github.brocadebyte.edunexus.media.domain.vo.VideoPlayVO;

/**
 * <p>
 * 媒资表，主要是视频文件 服务类
 * </p>
 *
 * @author 虎哥
 * @since 2022-06-30
 */
public interface IMediaService extends IService<Media> {

    String getUploadSignature();

    VideoPlayVO getPlaySignatureBySectionId(Long fileId);

    MediaDTO save(MediaUploadResultDTO mediaResult);

    void updateMediaProcedureResult(Media media);

    void deleteMedia(String fileId);

    VideoPlayVO getPlaySignatureByMediaId(Long mediaId);

    PageDTO<MediaVO> queryMediaPage(MediaQuery query);
}
